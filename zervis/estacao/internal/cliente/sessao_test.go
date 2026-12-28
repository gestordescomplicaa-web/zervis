package cliente

import (
	"bufio"
	"context"
	"crypto/sha1"
	"encoding/base64"
	"encoding/binary"
	"encoding/json"
	"io"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"
	"time"

	"zervis-estacao/internal/driver"
)

type driverFalso struct {
	cliques int
}

func (d *driverFalso) Capacidades() driver.Capacidades {
	return driver.Capacidades{SO: "linux", Backend: "teste", Janelas: true, Tela: true, Mouse: true, Largura: 1920, Altura: 1080}
}
func (d *driverFalso) ListarJanelas() ([]driver.Janela, error) {
	return []driver.Janela{
		{ID: "1", App: "kdenlive", Titulo: "Edicao", Ativa: true},
		{ID: "2", App: "1password", Titulo: "Senha Secreta"},
	}, nil
}
func (d *driverFalso) JanelaAtiva() (*driver.Janela, error) {
	return &driver.Janela{ID: "1", App: "kdenlive", Titulo: "Edicao", Ativa: true}, nil
}
func (d *driverFalso) FocarJanela(alvo string) (*driver.Janela, error) {
	return &driver.Janela{ID: "1", App: alvo, Ativa: true}, nil
}
func (d *driverFalso) CapturarTelaBytes(int) ([]byte, error) {
	return []byte("\xff\xd8\xffFAKEJPEG"), nil
}
func (d *driverFalso) PosicaoCursor() (int, int, bool)           { return 500, 400, true }
func (d *driverFalso) Mover(int, int) error                      { return nil }
func (d *driverFalso) Clicar(int, int, string, bool) error       { d.cliques++; return nil }
func (d *driverFalso) Arrastar(int, int, int, int, string) error { return nil }
func (d *driverFalso) Rolar(int, int, *int, *int) error          { return nil }
func (d *driverFalso) Digitar(string) error                      { return nil }
func (d *driverFalso) Tecla(string) error                        { return nil }
func (d *driverFalso) Atalho([]string) error                     { return nil }
func (d *driverFalso) AbrirApp(string) error                     { return nil }
func (d *driverFalso) IrWorkspace(string) error                  { return nil }
func (d *driverFalso) Maximizar() error                          { return nil }
func (d *driverFalso) Redimensionar(int, int) error              { return nil }
func (d *driverFalso) LerClipboard() (string, error)             { return "abc", nil }
func (d *driverFalso) EscreverClipboard(string) error            { return nil }

func lerQuadroServidor(r *bufio.Reader) (byte, []byte, error) {
	var cab [2]byte
	if _, err := io.ReadFull(r, cab[:]); err != nil {
		return 0, nil, err
	}
	op := cab[0] & 0x0F
	tam := int(cab[1] & 0x7F)
	if tam == 126 {
		var ext [2]byte
		_, _ = io.ReadFull(r, ext[:])
		tam = int(binary.BigEndian.Uint16(ext[:]))
	}
	var mask [4]byte
	_, _ = io.ReadFull(r, mask[:])
	carga := make([]byte, tam)
	if _, err := io.ReadFull(r, carga); err != nil {
		return 0, nil, err
	}
	for i := range carga {
		carga[i] ^= mask[i%4]
	}
	return op, carga, nil
}

func enviarTextoServidor(w io.Writer, texto string) error {
	dados := []byte(texto)
	var cab []byte
	if len(dados) < 126 {
		cab = []byte{0x81, byte(len(dados))}
	} else {
		cab = []byte{0x81, 126, byte(len(dados) >> 8), byte(len(dados))}
	}
	_, err := w.Write(append(cab, dados...))
	return err
}

func TestParearEConexaoWSPontaAPonta(t *testing.T) {
	verificado := make(chan error, 1)
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.URL.Path == "/estacao/parear" {
			_ = json.NewEncoder(w).Encode(map[string]any{
				"id": "e1", "nome": "Meu PC", "chave": "segredo-123", "temporaria": true,
			})
			return
		}
		if r.URL.Path != "/estacao/ws" || r.Header.Get("Authorization") != "Bearer segredo-123" {
			http.Error(w, "proibido", http.StatusForbidden)
			return
		}
		hj := w.(http.Hijacker)
		conn, rw, err := hj.Hijack()
		if err != nil {
			verificado <- err
			return
		}
		defer conn.Close()
		h := sha1.Sum([]byte(r.Header.Get("Sec-WebSocket-Key") + "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"))
		aceite := base64.StdEncoding.EncodeToString(h[:])
		_, _ = rw.WriteString("HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\nConnection: Upgrade\r\nSec-WebSocket-Accept: " + aceite + "\r\n\r\n")
		_ = rw.Flush()

		_, olaRaw, err := lerQuadroServidor(rw.Reader)
		if err != nil || !strings.Contains(string(olaRaw), `"tipo":"ola"`) {
			verificado <- io.ErrUnexpectedEOF
			return
		}
		_ = enviarTextoServidor(conn, `{"tipo":"bem_vindo","versao":"1","id":"e1"}`)

		// 1. Listar janelas (mascara 1Password).
		_ = enviarTextoServidor(conn, `{"tipo":"chamada","id":"r1","acao":"listar_janelas","args":{}}`)
		_, r1, _ := lerQuadroServidor(rw.Reader)
		if !strings.Contains(string(r1), `"[protegida]"`) {
			t.Errorf("esperava máscara em janela sensível: %s", string(r1))
		}

		// 2. Capturar tela em quadro binário.
		_ = enviarTextoServidor(conn, `{"tipo":"chamada","id":"r2","acao":"capturar_tela_bytes","args":{"qualidade":75}}`)
		op, r2, _ := lerQuadroServidor(rw.Reader)
		if op != 2 || !strings.HasPrefix(string(r2), "r2\n\xff\xd8\xffFAKEJPEG") {
			t.Errorf("quadro binário inesperado: op=%d len=%d", op, len(r2))
		}

		// 3. Ação fora do catálogo bloqueada na estação.
		_ = enviarTextoServidor(conn, `{"tipo":"chamada","id":"r3","acao":"bash","args":{}}`)
		_, r3, _ := lerQuadroServidor(rw.Reader)
		if !strings.Contains(string(r3), `"tipo":"erro"`) {
			t.Errorf("esperava erro para ação fora do catálogo: %s", string(r3))
		}

		// 4. Clique normal.
		_ = enviarTextoServidor(conn, `{"tipo":"chamada","id":"r4","acao":"clicar","args":{"x":100,"y":200}}`)
		_, r4, _ := lerQuadroServidor(rw.Reader)
		if !strings.Contains(string(r4), `"tipo":"ok"`) {
			t.Errorf("esperava ok no clique: %s", string(r4))
		}

		verificado <- nil
		// Encerra com código 4003 (revogada) para validar parada imediata.
		_, _ = conn.Write([]byte{0x88, 0x02, 0x0F, 0xA3})
	}))
	defer srv.Close()

	ctx, cancel := context.WithTimeout(context.Background(), 5*time.Second)
	defer cancel()

	cfg, err := Parear(ctx, srv.URL, "ABCD-EFGH", "Meu PC", true)
	if err != nil {
		t.Fatalf("falha ao parear: %v", err)
	}
	drv := &driverFalso{}
	errExec := Executar(ctx, cfg, drv)
	if err := <-verificado; err != nil {
		t.Fatalf("erro no servidor de teste: %v", err)
	}
	if errExec == nil || !strings.Contains(errExec.Error(), "revogada") {
		t.Fatalf("esperava encerramento por revogação 4003, obtido: %v", errExec)
	}
	if drv.cliques != 1 {
		t.Fatalf("esperado 1 clique, obtido %d", drv.cliques)
	}
}
