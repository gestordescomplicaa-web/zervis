// Package seguranca aplica a trava local fail-closed na Estação (ADR 0162).
package seguranca

import (
	"os"
	"path/filepath"
	"regexp"
	"sort"
	"strings"
)

var (
	// Catálogo fechado de ações RPC aceitas pela estação (nunca shell livre).
	acoesPermitidas = map[string]bool{
		"capacidades":         true,
		"listar_janelas":      true,
		"janela_ativa":        true,
		"focar_janela":        true,
		"capturar_tela_bytes": true,
		"arvore_ativa":        true,
		"posicao_cursor":      true,
		"mover":               true,
		"clicar":              true,
		"arrastar":            true,
		"rolar":               true,
		"digitar":             true,
		"tecla":               true,
		"atalho":              true,
		"abrir_app":           true,
		"ir_workspace":        true,
		"maximizar":           true,
		"redimensionar":       true,
		"ler_clipboard":       true,
		"escrever_clipboard":  true,
		"arquivos_recentes":   true,
	}

	AppsSensiveis = regexp.MustCompile(
		`(?i)\b(1password|bitwarden|keepass|keepassxc|keychain|seahorse|polkit|pinentry|sudo|gpg|authenticator|authy|gnome-keyring|kwallet|lastpass|dashlane|vault)\b`,
	)
	TitulosSensiveis = regexp.MustCompile(
		`(?i)\b(senha|password|passkey|2fa|otp|autenticador|internet\s*banking|bank|banco|pix|cart[aã]o|checkout|pagamento|cofre|chave\s*privada|seed\s*phrase|sudo|polkit)\b`,
	)
	AppValido = regexp.MustCompile(`^[a-zA-Z0-9][a-zA-Z0-9._ +-]{0,63}$`)

	atalhosProibidos = map[string]bool{
		"ctrl+alt+delete":    true,
		"ctrl+alt+backspace": true,
		"alt+f4":             true,
		"super+l":            true,
		"ctrl+alt+l":         true,
		"super+shift+q":      true,
	}

	extsBloqueadas = map[string]bool{
		".key": true, ".pem": true, ".p12": true, ".pfx": true,
		".kdbx": true, ".env": true, ".gpg": true,
	}

	pastasRecentes = map[string][]string{
		"videos":     {"Videos", "Vídeos"},
		"downloads":  {"Downloads"},
		"imagens":    {"Pictures", "Imagens"},
		"fotos":      {"Pictures", "Imagens"},
		"prints":     {"Pictures", "Imagens"},
		"desktop":    {"Desktop", "Área de trabalho"},
		"documentos": {"Documents", "Documentos"},
	}

	extsGrupo = map[string][]string{
		"video":     {".mp4", ".mkv", ".mov", ".webm", ".avi", ".m4v"},
		"videos":    {".mp4", ".mkv", ".mov", ".webm", ".avi", ".m4v"},
		"imagem":    {".png", ".jpg", ".jpeg", ".webp", ".gif"},
		"foto":      {".png", ".jpg", ".jpeg", ".webp", ".gif"},
		"audio":     {".mp3", ".wav", ".m4a", ".ogg", ".flac"},
		"documento": {".pdf", ".docx", ".xlsx", ".csv", ".txt", ".md", ".odt"},
	}
)

// AcaoPermitida retorna true apenas para ações do catálogo fechado.
func AcaoPermitida(acao string) bool {
	return acoesPermitidas[acao]
}

// JanelaSensivel retorna true se app ou título indicarem cofre, senha, autenticação ou banco.
func JanelaSensivel(app, titulo string) bool {
	return AppsSensiveis.MatchString(app) || TitulosSensiveis.MatchString(titulo)
}

// AtalhoProibido bloqueia atalhos destrutivos de sistema.
func AtalhoProibido(teclas []string) bool {
	norm := make([]string, 0, len(teclas))
	for _, t := range teclas {
		limpa := strings.ToLower(strings.TrimSpace(t))
		if limpa != "" {
			norm = append(norm, limpa)
		}
	}
	return atalhosProibidos[strings.Join(norm, "+")]
}

// NomeArquivoSensivel bloqueia dotfiles, extensões de segredo e nomes com senha/cofre.
func NomeArquivoSensivel(nome string) bool {
	if nome == "" || strings.HasPrefix(nome, ".") {
		return true
	}
	if extsBloqueadas[strings.ToLower(filepath.Ext(nome))] {
		return true
	}
	norm := strings.NewReplacer("_", " ", "-", " ").Replace(nome)
	return AppsSensiveis.MatchString(norm) || TitulosSensiveis.MatchString(norm)
}

// ArquivoRecente representa uma entrada segura de arquivo local.
type ArquivoRecente struct {
	Nome         string `json:"nome"`
	Caminho      string `json:"caminho"`
	Pasta        string `json:"pasta"`
	TamanhoKB    int64  `json:"tamanho_kb"`
	ModificadoEm string `json:"modificado_em"`
	mtime        int64
}

// ListarArquivosRecentes varre as pastas padrão do usuário (fail-closed, sem symlinks/dotfiles).
func ListarArquivosRecentes(baseHome, pasta, extensao string, limite int) []ArquivoRecente {
	if baseHome == "" {
		h, err := os.UserHomeDir()
		if err != nil {
			return nil
		}
		baseHome = h
	}
	var dirs []string
	chave := strings.ToLower(strings.TrimSpace(pasta))
	if chave != "" {
		d, ok := pastasRecentes[chave]
		if !ok {
			return nil
		}
		dirs = d
	} else {
		dirs = []string{"Videos", "Vídeos", "Downloads", "Pictures", "Imagens", "Desktop", "Área de trabalho", "Documents", "Documentos"}
	}

	var exts map[string]bool
	extLimpa := strings.ToLower(strings.TrimSpace(extensao))
	if grupo, ok := extsGrupo[extLimpa]; ok {
		exts = make(map[string]bool, len(grupo))
		for _, e := range grupo {
			exts[e] = true
		}
	} else if extLimpa != "" {
		if !strings.HasPrefix(extLimpa, ".") {
			extLimpa = "." + extLimpa
		}
		exts = map[string]bool{extLimpa: true}
	}

	vistos := map[string]bool{}
	var lista []ArquivoRecente
	varridos := 0
	for _, nomeDir := range dirs {
		raiz := filepath.Join(baseHome, nomeDir)
		real, err := filepath.EvalSymlinks(raiz)
		if err != nil || vistos[real] {
			continue
		}
		vistos[real] = true
		varrerDir(real, nomeDir, 0, exts, &varridos, &lista)
	}

	sort.Slice(lista, func(i, j int) bool { return lista[i].mtime > lista[j].mtime })
	if limite < 1 {
		limite = 10
	}
	if limite > 25 {
		limite = 25
	}
	if len(lista) > limite {
		lista = lista[:limite]
	}
	return lista
}

func varrerDir(dir, nomeDir string, prof int, exts map[string]bool, varridos *int, lista *[]ArquivoRecente) {
	entradas, err := os.ReadDir(dir)
	if err != nil {
		return
	}
	for _, e := range entradas {
		if *varridos >= 2000 {
			return
		}
		*varridos++
		nome := e.Name()
		if strings.HasPrefix(nome, ".") || e.Type()&os.ModeSymlink != 0 {
			continue
		}
		caminho := filepath.Join(dir, nome)
		if e.IsDir() {
			if prof == 0 {
				varrerDir(caminho, nomeDir, 1, exts, varridos, lista)
			}
			continue
		}
		if NomeArquivoSensivel(nome) {
			continue
		}
		if len(exts) > 0 && !exts[strings.ToLower(filepath.Ext(nome))] {
			continue
		}
		info, err := e.Info()
		if err != nil || !info.Mode().IsRegular() {
			continue
		}
		kb := (info.Size() + 512) / 1024
		if kb < 1 {
			kb = 1
		}
		*lista = append(*lista, ArquivoRecente{
			Nome:         nome,
			Caminho:      caminho,
			Pasta:        nomeDir,
			TamanhoKB:    kb,
			ModificadoEm: info.ModTime().Format("2006-01-02 15:04"),
			mtime:        info.ModTime().UnixNano(),
		})
	}
}
