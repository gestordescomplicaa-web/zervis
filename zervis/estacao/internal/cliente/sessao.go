// Package cliente gerencia pareamento, persistência segura e o túnel WebSocket com a Central.
package cliente

import (
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"log"
	"net/http"
	"net/url"
	"os"
	"path/filepath"
	"strings"
	"time"

	"zervis-estacao/internal/driver"
	"zervis-estacao/internal/ws"
)

const (
	VersaoProtocolo = "1"
	IntervaloPing   = 15 * time.Second
)

// Config guarda o endereço da Central e a chave Bearer (nunca gravada se Temporaria=true).
type Config struct {
	Endereco   string `json:"endereco"`
	ID         string `json:"id"`
	Nome       string `json:"nome"`
	Chave      string `json:"chave"`
	Temporaria bool   `json:"temporaria,omitempty"`
}

// CaminhoConfig devolve o caminho padrão do arquivo de conexão (`0600`).
func CaminhoConfig() (string, error) {
	dir, err := os.UserConfigDir()
	if err != nil {
		return "", err
	}
	return filepath.Join(dir, "zervis-estacao", "conexao.json"), nil
}

// CarregarConfig lê a conexão salva de um pareamento anterior.
func CarregarConfig(caminho string) (Config, error) {
	dados, err := os.ReadFile(caminho)
	if err != nil {
		return Config{}, err
	}
	var cfg Config
	if err := json.Unmarshal(dados, &cfg); err != nil {
		return Config{}, err
	}
	if cfg.Endereco == "" || cfg.Chave == "" {
		return Config{}, errors.New("arquivo de configuração incompleto")
	}
	return cfg, nil
}

// SalvarConfig grava a configuração em `0600` (ignorado em modo temporário).
func SalvarConfig(caminho string, cfg Config) error {
	if cfg.Temporaria {
		return nil
	}
	if err := os.MkdirAll(filepath.Dir(caminho), 0o700); err != nil {
		return err
	}
	dados, err := json.MarshalIndent(cfg, "", "  ")
	if err != nil {
		return err
	}
	tmp := caminho + ".next"
	if err := os.WriteFile(tmp, dados, 0o600); err != nil {
		return err
	}
	return os.Rename(tmp, caminho)
}

// NormalizarEndereco garante http(s):// sem barra no final.
func NormalizarEndereco(raw string) (string, error) {
	limpo := strings.TrimRight(strings.TrimSpace(raw), "/")
	if limpo == "" {
		return "", errors.New("endereço da Central vazio")
	}
	if !strings.Contains(limpo, "://") {
		limpo = "https://" + limpo
	}
	u, err := url.Parse(limpo)
	if err != nil || u.Host == "" {
		return "", fmt.Errorf("endereço inválido: %q", raw)
	}
	if u.Scheme != "http" && u.Scheme != "https" {
		return "", fmt.Errorf("use http:// ou https:// (recebido %q)", u.Scheme)
	}
	return strings.TrimRight(u.String(), "/"), nil
}

// Parear troca o código de 8 letras gerado no painel pela chave Bearer única.
func Parear(ctx context.Context, baseURL, codigo, nome string, temporaria bool) (Config, error) {
	endereco, err := NormalizarEndereco(baseURL)
	if err != nil {
		return Config{}, err
	}
	if strings.TrimSpace(nome) == "" {
		if h, err := os.Hostname(); err == nil && h != "" {
			nome = h
		} else {
			nome = "Computador"
		}
	}
	corpo, _ := json.Marshal(map[string]any{
		"codigo":     codigo,
		"nome":       nome,
		"temporaria": temporaria,
	})
	req, err := http.NewRequestWithContext(ctx, http.MethodPost, endereco+"/estacao/parear", bytes.NewReader(corpo))
	if err != nil {
		return Config{}, err
	}
	req.Header.Set("Content-Type", "application/json")
	resp, err := (&http.Client{Timeout: 15 * time.Second}).Do(req)
	if err != nil {
		return Config{}, fmt.Errorf("não foi possível alcançar a Central: %w", err)
	}
	defer resp.Body.Close()

	bruto, _ := io.ReadAll(io.LimitReader(resp.Body, 16*1024))
	var parsed map[string]any
	_ = json.Unmarshal(bruto, &parsed)
	if resp.StatusCode != http.StatusOK {
		msg, _ := parsed["erro"].(string)
		if msg == "" {
			msg = fmt.Sprintf("HTTP %d", resp.StatusCode)
		}
		return Config{}, fmt.Errorf("pareamento recusado: %s", msg)
	}
	chave, _ := parsed["chave"].(string)
	id, _ := parsed["id"].(string)
	rotulo, _ := parsed["nome"].(string)
	if chave == "" || id == "" {
		return Config{}, errors.New("resposta de pareamento incompleta")
	}
	return Config{
		Endereco:   endereco,
		ID:         id,
		Nome:       rotulo,
		Chave:      chave,
		Temporaria: temporaria,
	}, nil
}

func enderecoWS(baseHTTP string) string {
	if strings.HasPrefix(baseHTTP, "https://") {
		return "wss://" + strings.TrimPrefix(baseHTTP, "https://") + "/estacao/ws"
	}
	return "ws://" + strings.TrimPrefix(baseHTTP, "http://") + "/estacao/ws"
}

// ConectarUmaVez executa um ciclo completo de conexão até cair ou `ctx` ser cancelado.
func ConectarUmaVez(ctx context.Context, cfg Config, drv driver.Driver) error {
	c, err := ws.Conectar(ctx, enderecoWS(cfg.Endereco), map[string]string{
		"Authorization": "Bearer " + cfg.Chave,
	})
	if err != nil {
		return err
	}
	defer c.Fechar(1000)

	go func() {
		<-ctx.Done()
		_ = c.Fechar(1000)
	}()

	caps := drv.Capacidades()
	ola, _ := json.Marshal(map[string]any{
		"tipo":        "ola",
		"versao":      VersaoProtocolo,
		"so":          caps.SO,
		"backend":     caps.Backend,
		"nome":        cfg.Nome,
		"capacidades": caps,
	})
	if err := c.Texto(string(ola)); err != nil {
		return err
	}

	_, bruto, err := c.Ler()
	if err != nil {
		return err
	}
	var boasVindas map[string]any
	if err := json.Unmarshal(bruto, &boasVindas); err != nil || boasVindas["tipo"] != "bem_vindo" {
		return errors.New("handshake inesperado da Central")
	}
	log.Printf("Conectado à Central (%s) como %q [%s/%s]. Pressione Ctrl+C para encerrar.",
		cfg.Endereco, cfg.Nome, caps.SO, caps.Backend)

	pararPing := make(chan struct{})
	defer close(pararPing)
	go func() {
		ticker := time.NewTicker(IntervaloPing)
		defer ticker.Stop()
		for {
			select {
			case <-ticker.C:
				if err := c.Texto(`{"tipo":"ping"}`); err != nil {
					return
				}
			case <-pararPing:
				return
			case <-ctx.Done():
				return
			}
		}
	}()

	for {
		tipo, carga, err := c.Ler()
		if err != nil {
			return err
		}
		if tipo != ws.OpTexto {
			continue
		}
		var msg struct {
			Tipo string         `json:"tipo"`
			ID   string         `json:"id"`
			Acao string         `json:"acao"`
			Args map[string]any `json:"args"`
		}
		if err := json.Unmarshal(carga, &msg); err != nil {
			continue
		}
		switch msg.Tipo {
		case "ping":
			_ = c.Texto(`{"tipo":"pong"}`)
		case "pong":
			continue
		case "chamada":
			if msg.ID == "" {
				continue
			}
			res, err := driver.Despachar(drv, msg.Acao, msg.Args)
			if err != nil {
				log.Printf("acao %s -> erro: %v", msg.Acao, err)
				erroJSON, _ := json.Marshal(map[string]any{
					"tipo":     "erro",
					"id":       msg.ID,
					"mensagem": err.Error(),
				})
				if werr := c.Texto(string(erroJSON)); werr != nil {
					return werr
				}
				continue
			}
			if bin, ok := res.(driver.ResultadoBinario); ok {
				quadro := make([]byte, 0, len(msg.ID)+1+len(bin.Dados))
				quadro = append(quadro, []byte(msg.ID)...)
				quadro = append(quadro, '\n')
				quadro = append(quadro, bin.Dados...)
				if werr := c.Binario(quadro); werr != nil {
					return werr
				}
				continue
			}
			okJSON, _ := json.Marshal(map[string]any{
				"tipo":      "ok",
				"id":        msg.ID,
				"resultado": res,
			})
			if werr := c.Texto(string(okJSON)); werr != nil {
				return werr
			}
		}
	}
}

// Executar mantém a estação conectada com reconexão automática até revogação (4003) ou Ctrl+C.
func Executar(ctx context.Context, cfg Config, drv driver.Driver) error {
	espera := time.Second
	for {
		err := ConectarUmaVez(ctx, cfg, drv)
		if ctx.Err() != nil {
			return nil
		}
		var fechou *ws.FechouErro
		if errors.As(err, &fechou) && fechou.Codigo == 4003 {
			return errors.New("estação revogada no painel da Central")
		}
		if cfg.Temporaria {
			return err
		}
		log.Printf("Conexão encerrada (%v). Reconectando em %s...", err, espera)
		select {
		case <-time.After(espera):
		case <-ctx.Done():
			return nil
		}
		if espera < 15*time.Second {
			espera *= 2
		}
	}
}
