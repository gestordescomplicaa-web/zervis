// Package ws implementa um cliente WebSocket RFC 6455 mínimo usando apenas a biblioteca padrão Go.
package ws

import (
	"bufio"
	"context"
	"crypto/rand"
	"crypto/sha1"
	"crypto/tls"
	"encoding/base64"
	"encoding/binary"
	"errors"
	"fmt"
	"io"
	"net"
	"net/http"
	"net/url"
	"strings"
	"sync"
	"time"
)

const (
	OpTexto   = 1
	OpBinario = 2
	OpFechar  = 8
	OpPing    = 9
	OpPong    = 10

	wsGUID      = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"
	MaxMensagem = 3 * 1024 * 1024 // 3 MiB (mesmo teto do EstacaoHub)
)

// FechouErro indica encerramento da conexão WebSocket com código opcional (4000-4999).
type FechouErro struct {
	Codigo int
	Motivo string
}

func (e *FechouErro) Error() string {
	if e.Codigo > 0 {
		return fmt.Sprintf("websocket fechado (%d): %s", e.Codigo, e.Motivo)
	}
	return fmt.Sprintf("websocket fechado: %s", e.Motivo)
}

// Conexao representa um túnel WebSocket cliente com escrita protegida por mutex.
type Conexao struct {
	conn    net.Conn
	leitor  *bufio.Reader
	trava   sync.Mutex
	fechada bool
}

// Conectar abre uma conexão ws:// ou wss:// com cabeçalhos opcionais (ex.: Authorization).
func Conectar(ctx context.Context, endereco string, cabecalhos map[string]string) (*Conexao, error) {
	u, err := url.Parse(endereco)
	if err != nil {
		return nil, fmt.Errorf("endereço inválido: %w", err)
	}
	seguro := false
	switch strings.ToLower(u.Scheme) {
	case "wss", "https":
		seguro = true
	case "ws", "http":
		seguro = false
	default:
		return nil, fmt.Errorf("esquema não suportado: %s", u.Scheme)
	}

	host := u.Host
	if !strings.Contains(host, ":") {
		if seguro {
			host += ":443"
		} else {
			host += ":80"
		}
	}

	dialer := &net.Dialer{Timeout: 15 * time.Second}
	rawConn, err := dialer.DialContext(ctx, "tcp", host)
	if err != nil {
		return nil, err
	}
	if tcp, ok := rawConn.(*net.TCPConn); ok {
		_ = tcp.SetNoDelay(true)
	}

	conn := rawConn
	if seguro {
		tlsConn := tls.Client(rawConn, &tls.Config{
			ServerName: u.Hostname(),
			MinVersion: tls.VersionTLS12,
		})
		if err := tlsConn.HandshakeContext(ctx); err != nil {
			_ = rawConn.Close()
			return nil, err
		}
		conn = tlsConn
	}

	chaveBytes := make([]byte, 16)
	if _, err := rand.Read(chaveBytes); err != nil {
		_ = conn.Close()
		return nil, err
	}
	chave := base64.StdEncoding.EncodeToString(chaveBytes)

	caminho := u.RequestURI()
	if caminho == "" {
		caminho = "/"
	}
	var req strings.Builder
	fmt.Fprintf(&req, "GET %s HTTP/1.1\r\n", caminho)
	fmt.Fprintf(&req, "Host: %s\r\n", u.Host)
	req.WriteString("Upgrade: websocket\r\n")
	req.WriteString("Connection: Upgrade\r\n")
	fmt.Fprintf(&req, "Sec-WebSocket-Key: %s\r\n", chave)
	req.WriteString("Sec-WebSocket-Version: 13\r\n")
	for k, v := range cabecalhos {
		fmt.Fprintf(&req, "%s: %s\r\n", k, v)
	}
	req.WriteString("\r\n")

	_ = conn.SetDeadline(time.Now().Add(15 * time.Second))
	if _, err := io.WriteString(conn, req.String()); err != nil {
		_ = conn.Close()
		return nil, err
	}

	leitor := bufio.NewReaderSize(conn, 32*1024)
	resp, err := http.ReadResponse(leitor, &http.Request{Method: http.MethodGet})
	if err != nil {
		_ = conn.Close()
		return nil, err
	}
	_ = resp.Body.Close()
	_ = conn.SetDeadline(time.Time{})

	if resp.StatusCode != http.StatusSwitchingProtocols {
		_ = conn.Close()
		return nil, fmt.Errorf("handshake recusado (HTTP %d)", resp.StatusCode)
	}

	esperado := aceitarChave(chave)
	if resp.Header.Get("Sec-WebSocket-Accept") != esperado {
		_ = conn.Close()
		return nil, errors.New("Sec-WebSocket-Accept inválido")
	}

	return &Conexao{conn: conn, leitor: leitor}, nil
}

func aceitarChave(chave string) string {
	h := sha1.Sum([]byte(chave + wsGUID))
	return base64.StdEncoding.EncodeToString(h[:])
}

// Ler aguarda a próxima mensagem completa (texto ou binária), respondendo pings sozinho.
func (c *Conexao) Ler() (int, []byte, error) {
	var partes []byte
	tipo := 0
	for {
		var cab [2]byte
		if _, err := io.ReadFull(c.leitor, cab[:]); err != nil {
			return 0, nil, &FechouErro{Motivo: err.Error()}
		}
		fim := (cab[0] & 0x80) != 0
		opcode := int(cab[0] & 0x0F)
		mascarado := (cab[1] & 0x80) != 0
		tam := uint64(cab[1] & 0x7F)
		if tam == 126 {
			var ext [2]byte
			if _, err := io.ReadFull(c.leitor, ext[:]); err != nil {
				return 0, nil, &FechouErro{Motivo: err.Error()}
			}
			tam = uint64(binary.BigEndian.Uint16(ext[:]))
		} else if tam == 127 {
			var ext [8]byte
			if _, err := io.ReadFull(c.leitor, ext[:]); err != nil {
				return 0, nil, &FechouErro{Motivo: err.Error()}
			}
			tam = binary.BigEndian.Uint64(ext[:])
		}
		if tam > MaxMensagem || uint64(len(partes))+tam > MaxMensagem {
			_ = c.Fechar(1009)
			return 0, nil, &FechouErro{Codigo: 1009, Motivo: "mensagem acima do limite"}
		}
		var mascara [4]byte
		if mascarado {
			if _, err := io.ReadFull(c.leitor, mascara[:]); err != nil {
				return 0, nil, &FechouErro{Motivo: err.Error()}
			}
		}
		carga := make([]byte, tam)
		if _, err := io.ReadFull(c.leitor, carga); err != nil {
			return 0, nil, &FechouErro{Motivo: err.Error()}
		}
		if mascarado {
			for i := range carga {
				carga[i] ^= mascara[i%4]
			}
		}

		switch opcode {
		case OpFechar:
			cod := 0
			if len(carga) >= 2 {
				cod = int(binary.BigEndian.Uint16(carga[:2]))
			}
			_ = c.Fechar(0)
			return 0, nil, &FechouErro{Codigo: cod, Motivo: "encerrado pelo servidor"}
		case OpPing:
			_ = c.enviar(OpPong, carga)
			continue
		case OpPong:
			continue
		case OpTexto, OpBinario:
			tipo = opcode
		}

		partes = append(partes, carga...)
		if fim {
			return tipo, partes, nil
		}
	}
}

func (c *Conexao) enviar(opcode int, carga []byte) error {
	c.trava.Lock()
	defer c.trava.Unlock()
	if c.fechada {
		return &FechouErro{Motivo: "conexão já encerrada"}
	}

	var mascara [4]byte
	if _, err := rand.Read(mascara[:]); err != nil {
		return err
	}

	n := len(carga)
	cab := make([]byte, 0, 14)
	cab = append(cab, byte(0x80|opcode))
	switch {
	case n < 126:
		cab = append(cab, byte(0x80|n))
	case n < 65536:
		cab = append(cab, 0x80|126, byte(n>>8), byte(n))
	default:
		var ext [8]byte
		binary.BigEndian.PutUint64(ext[:], uint64(n))
		cab = append(cab, 0x80|127)
		cab = append(cab, ext[:]...)
	}
	cab = append(cab, mascara[:]...)

	mascarada := make([]byte, n)
	for i := range carga {
		mascarada[i] = carga[i] ^ mascara[i%4]
	}

	if _, err := c.conn.Write(cab); err != nil {
		return err
	}
	if n > 0 {
		if _, err := c.conn.Write(mascarada); err != nil {
			return err
		}
	}
	return nil
}

// Texto envia uma mensagem de texto UTF-8 mascarada.
func (c *Conexao) Texto(msg string) error {
	return c.enviar(OpTexto, []byte(msg))
}

// Binario envia um quadro binário mascarado.
func (c *Conexao) Binario(dados []byte) error {
	return c.enviar(OpBinario, dados)
}

// Fechar envia o quadro de fechamento (se aberto) e encerra o socket TCP.
func (c *Conexao) Fechar(codigo int) error {
	c.trava.Lock()
	if c.fechada {
		c.trava.Unlock()
		return nil
	}
	c.fechada = true
	c.trava.Unlock()

	var carga []byte
	if codigo > 0 {
		carga = []byte{byte(codigo >> 8), byte(codigo)}
	}
	var mascara [4]byte
	_, _ = rand.Read(mascara[:])
	cab := []byte{0x80 | OpFechar, byte(0x80 | len(carga)), mascara[0], mascara[1], mascara[2], mascara[3]}
	for i := range carga {
		carga[i] ^= mascara[i%4]
	}
	_, _ = c.conn.Write(append(cab, carga...))
	return c.conn.Close()
}
