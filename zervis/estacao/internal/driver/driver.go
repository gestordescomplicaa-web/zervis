// Package driver encapsula as operações nativas de tela, mouse, teclado e janelas na Estação.
package driver

import (
	"errors"
	"fmt"
	"strings"

	"zervis-estacao/internal/seguranca"
)

// Janela representa uma janela aberta no desktop do usuário.
type Janela struct {
	ID        string `json:"id"`
	App       string `json:"app"`
	Titulo    string `json:"titulo"`
	X         int    `json:"x"`
	Y         int    `json:"y"`
	Largura   int    `json:"largura"`
	Altura    int    `json:"altura"`
	Ativa     bool   `json:"ativa"`
	Workspace string `json:"workspace"`
}

// Capacidades descreve os recursos disponíveis no computador local.
type Capacidades struct {
	SO        string `json:"so"`
	Backend   string `json:"backend"`
	Janelas   bool   `json:"janelas"`
	Tela      bool   `json:"tela"`
	Mouse     bool   `json:"mouse"`
	Teclado   bool   `json:"teclado"`
	Arvore    bool   `json:"arvore"`
	Clipboard bool   `json:"clipboard"`
	Largura   int    `json:"largura"`
	Altura    int    `json:"altura"`
}

// Driver define as operações suportadas por cada sistema operacional.
type Driver interface {
	Capacidades() Capacidades
	ListarJanelas() ([]Janela, error)
	JanelaAtiva() (*Janela, error)
	FocarJanela(alvo string) (*Janela, error)
	CapturarTelaBytes(qualidade int) ([]byte, error)
	PosicaoCursor() (int, int, bool)
	Mover(x, y int) error
	Clicar(x, y int, botao string, duplo bool) error
	Arrastar(ox, oy, dx, dy int, botao string) error
	Rolar(dx, dy int, x, y *int) error
	Digitar(texto string) error
	Tecla(nome string) error
	Atalho(teclas []string) error
	AbrirApp(nome string) error
	IrWorkspace(alvo string) error
	Maximizar() error
	Redimensionar(largura, altura int) error
	LerClipboard() (string, error)
	EscreverClipboard(texto string) error
}

// ResultadoBinario sinaliza retorno de frame JPEG para envio em quadro binário.
type ResultadoBinario struct {
	Dados []byte
}

func asInt(args map[string]any, chave string, padrao int) int {
	v, ok := args[chave]
	if !ok || v == nil {
		return padrao
	}
	switch n := v.(type) {
	case float64:
		return int(n)
	case int:
		return n
	default:
		return padrao
	}
}

func asOptInt(args map[string]any, chave string) *int {
	v, ok := args[chave]
	if !ok || v == nil {
		return nil
	}
	n := asInt(args, chave, 0)
	return &n
}

func asStr(args map[string]any, chave string) string {
	v, ok := args[chave]
	if !ok || v == nil {
		return ""
	}
	s, _ := v.(string)
	return s
}

func asBool(args map[string]any, chave string) bool {
	v, ok := args[chave]
	if !ok || v == nil {
		return false
	}
	b, _ := v.(bool)
	return b
}

func asStrSlice(args map[string]any, chave string) []string {
	v, ok := args[chave]
	if !ok || v == nil {
		return nil
	}
	raw, ok := v.([]any)
	if !ok {
		return nil
	}
	out := make([]string, 0, len(raw))
	for _, item := range raw {
		if s, ok := item.(string); ok && strings.TrimSpace(s) != "" {
			out = append(out, s)
		}
	}
	return out
}

func checarJanelaAtivaSegura(d Driver) error {
	ativa, err := d.JanelaAtiva()
	if err != nil || ativa == nil {
		return nil
	}
	if seguranca.JanelaSensivel(ativa.App, ativa.Titulo) {
		return fmt.Errorf("janela sensível bloqueada na estação (%s)", ativa.App)
	}
	return nil
}

// Despachar valida o catálogo fechado e a trava local antes de acionar o driver do SO.
func Despachar(d Driver, acao string, args map[string]any) (any, error) {
	if !seguranca.AcaoPermitida(acao) {
		return nil, fmt.Errorf("ação %q fora do catálogo permitido na estação", acao)
	}
	if args == nil {
		args = map[string]any{}
	}

	switch acao {
	case "capacidades":
		return d.Capacidades(), nil
	case "listar_janelas":
		janelas, err := d.ListarJanelas()
		if err != nil {
			return nil, err
		}
		filtradas := make([]Janela, 0, len(janelas))
		for _, j := range janelas {
			if seguranca.JanelaSensivel(j.App, j.Titulo) {
				j.Titulo = "[protegida]"
			}
			filtradas = append(filtradas, j)
		}
		return filtradas, nil
	case "janela_ativa":
		j, err := d.JanelaAtiva()
		if err != nil || j == nil {
			return nil, err
		}
		if seguranca.JanelaSensivel(j.App, j.Titulo) {
			j.Titulo = "[protegida]"
		}
		return j, nil
	case "focar_janela":
		alvo := strings.TrimSpace(asStr(args, "alvo"))
		if alvo == "" {
			return nil, errors.New("informe a janela alvo")
		}
		if seguranca.JanelaSensivel(alvo, alvo) {
			return nil, errors.New("janela sensível bloqueada na estação")
		}
		return d.FocarJanela(alvo)
	case "capturar_tela_bytes":
		if err := checarJanelaAtivaSegura(d); err != nil {
			return nil, err
		}
		q := asInt(args, "qualidade", 75)
		dados, err := d.CapturarTelaBytes(q)
		if err != nil {
			return nil, err
		}
		return ResultadoBinario{Dados: dados}, nil
	case "arvore_ativa":
		return []any{}, nil
	case "posicao_cursor":
		x, y, ok := d.PosicaoCursor()
		if !ok {
			return nil, nil
		}
		return map[string]int{"x": x, "y": y}, nil
	case "mover":
		if err := checarJanelaAtivaSegura(d); err != nil {
			return nil, err
		}
		return map[string]bool{"ok": true}, d.Mover(asInt(args, "x", 0), asInt(args, "y", 0))
	case "clicar":
		if err := checarJanelaAtivaSegura(d); err != nil {
			return nil, err
		}
		botao := asStr(args, "botao")
		if botao == "" {
			botao = "esquerdo"
		}
		return map[string]bool{"ok": true}, d.Clicar(
			asInt(args, "x", 0), asInt(args, "y", 0), botao, asBool(args, "duplo"),
		)
	case "arrastar":
		if err := checarJanelaAtivaSegura(d); err != nil {
			return nil, err
		}
		botao := asStr(args, "botao")
		if botao == "" {
			botao = "esquerdo"
		}
		return map[string]bool{"ok": true}, d.Arrastar(
			asInt(args, "origem_x", 0), asInt(args, "origem_y", 0),
			asInt(args, "destino_x", 0), asInt(args, "destino_y", 0),
			botao,
		)
	case "rolar":
		if err := checarJanelaAtivaSegura(d); err != nil {
			return nil, err
		}
		return map[string]bool{"ok": true}, d.Rolar(
			asInt(args, "dx", 0), asInt(args, "dy", 0),
			asOptInt(args, "x"), asOptInt(args, "y"),
		)
	case "digitar":
		if err := checarJanelaAtivaSegura(d); err != nil {
			return nil, err
		}
		return map[string]bool{"ok": true}, d.Digitar(asStr(args, "texto"))
	case "tecla":
		if err := checarJanelaAtivaSegura(d); err != nil {
			return nil, err
		}
		return map[string]bool{"ok": true}, d.Tecla(asStr(args, "nome"))
	case "atalho":
		if err := checarJanelaAtivaSegura(d); err != nil {
			return nil, err
		}
		teclas := asStrSlice(args, "teclas")
		if seguranca.AtalhoProibido(teclas) {
			return nil, errors.New("atalho proibido bloqueado na estação")
		}
		return map[string]bool{"ok": true}, d.Atalho(teclas)
	case "abrir_app":
		nome := strings.TrimSpace(asStr(args, "nome"))
		if !seguranca.AppValido.MatchString(nome) {
			return nil, fmt.Errorf("nome de aplicativo inválido: %q", nome)
		}
		if seguranca.JanelaSensivel(nome, nome) {
			return nil, errors.New("aplicativo sensível bloqueado na estação")
		}
		return map[string]bool{"ok": true}, d.AbrirApp(nome)
	case "ir_workspace":
		return map[string]bool{"ok": true}, d.IrWorkspace(asStr(args, "alvo"))
	case "maximizar":
		if err := checarJanelaAtivaSegura(d); err != nil {
			return nil, err
		}
		return map[string]bool{"ok": true}, d.Maximizar()
	case "redimensionar":
		if err := checarJanelaAtivaSegura(d); err != nil {
			return nil, err
		}
		return map[string]bool{"ok": true}, d.Redimensionar(
			asInt(args, "largura", 1280), asInt(args, "altura", 800),
		)
	case "ler_clipboard":
		if err := checarJanelaAtivaSegura(d); err != nil {
			return nil, err
		}
		texto, err := d.LerClipboard()
		if err != nil {
			return nil, err
		}
		return map[string]string{"texto": texto}, nil
	case "escrever_clipboard":
		return map[string]bool{"ok": true}, d.EscreverClipboard(asStr(args, "texto"))
	case "arquivos_recentes":
		itens := seguranca.ListarArquivosRecentes(
			"", asStr(args, "pasta"), asStr(args, "extensao"), asInt(args, "limite", 10),
		)
		return map[string]any{"arquivos": itens, "total": len(itens)}, nil
	default:
		return nil, fmt.Errorf("ação não implementada: %s", acao)
	}
}
