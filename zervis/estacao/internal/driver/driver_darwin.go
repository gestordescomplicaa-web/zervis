//go:build darwin

package driver

import (
	"bytes"
	"context"
	"errors"
	"fmt"
	"os"
	"os/exec"
	"path/filepath"
	"strings"
	"time"
)

const cmdTimeout = 8 * time.Second

type driverDarwin struct{}

// Novo cria o driver nativo para macOS (osascript, screencapture, pbcopy/pbpaste, cliclick).
func Novo() Driver {
	return &driverDarwin{}
}

func tem(bin string) bool {
	_, err := exec.LookPath(bin)
	return err == nil
}

func rodar(entrada, nome string, args ...string) (string, error) {
	ctx, cancel := context.WithTimeout(context.Background(), cmdTimeout)
	defer cancel()
	cmd := exec.CommandContext(ctx, nome, args...)
	if entrada != "" {
		cmd.Stdin = strings.NewReader(entrada)
	}
	var out, errBuf bytes.Buffer
	cmd.Stdout = &out
	cmd.Stderr = &errBuf
	if err := cmd.Run(); err != nil {
		msg := strings.TrimSpace(errBuf.String())
		if msg == "" {
			msg = err.Error()
		}
		return out.String(), fmt.Errorf("%s: %s", nome, msg)
	}
	return strings.TrimSpace(out.String()), nil
}

func (d *driverDarwin) Capacidades() Capacidades {
	return Capacidades{
		SO:        "macos",
		Backend:   "applescript",
		Janelas:   tem("osascript"),
		Tela:      tem("screencapture"),
		Mouse:     tem("cliclick"),
		Teclado:   tem("osascript"),
		Clipboard: tem("pbcopy") && tem("pbpaste"),
	}
}

func (d *driverDarwin) ListarJanelas() ([]Janela, error) {
	script := `tell application "System Events"
set frontName to name of first application process whose frontmost is true
set out to {}
repeat with p in (every application process whose background only is false)
  set pname to name of p
  repeat with w in windows of p
    set end of out to pname & tab & (name of w) & tab & (pname = frontName)
  end repeat
end repeat
return out
end tell`
	out, err := rodar("", "osascript", "-e", script)
	if err != nil {
		return nil, err
	}
	var lista []Janela
	for i, item := range strings.Split(out, ", ") {
		partes := strings.Split(item, "\t")
		if len(partes) < 2 {
			continue
		}
		lista = append(lista, Janela{
			ID:     fmt.Sprintf("mac-%d", i+1),
			App:    strings.TrimSpace(partes[0]),
			Titulo: strings.TrimSpace(partes[1]),
			Ativa:  len(partes) > 2 && strings.EqualFold(strings.TrimSpace(partes[2]), "true"),
		})
	}
	return lista, nil
}

func (d *driverDarwin) JanelaAtiva() (*Janela, error) {
	lista, err := d.ListarJanelas()
	if err != nil || len(lista) == 0 {
		return nil, nil
	}
	for i := range lista {
		if lista[i].Ativa {
			return &lista[i], nil
		}
	}
	return &lista[0], nil
}

func (d *driverDarwin) FocarJanela(alvo string) (*Janela, error) {
	lista, err := d.ListarJanelas()
	if err != nil {
		return nil, err
	}
	termo := strings.ToLower(strings.TrimSpace(alvo))
	for i := range lista {
		j := &lista[i]
		if strings.ToLower(j.ID) == termo || strings.Contains(strings.ToLower(j.App), termo) || strings.Contains(strings.ToLower(j.Titulo), termo) {
			_, err := rodar("", "osascript", "-e", fmt.Sprintf(`tell application "System Events" to set frontmost of process %q to true`, j.App))
			return j, err
		}
	}
	return nil, fmt.Errorf("janela %q não encontrada", alvo)
}

func (d *driverDarwin) CapturarTelaBytes(qualidade int) ([]byte, error) {
	tmp := filepath.Join(os.TempDir(), fmt.Sprintf("zervis-estacao-%d.jpg", time.Now().UnixNano()))
	defer os.Remove(tmp)
	if _, err := rodar("", "screencapture", "-x", "-t", "jpg", tmp); err != nil {
		return nil, err
	}
	return os.ReadFile(tmp)
}

func (d *driverDarwin) PosicaoCursor() (int, int, bool) {
	out, err := rodar("", "cliclick", "p:.")
	if err != nil {
		return 0, 0, false
	}
	var x, y int
	if _, err := fmt.Sscanf(out, "%d,%d", &x, &y); err != nil {
		return 0, 0, false
	}
	return x, y, true
}

func (d *driverDarwin) Mover(x, y int) error {
	_, err := rodar("", "cliclick", fmt.Sprintf("m:%d,%d", x, y))
	return err
}

func (d *driverDarwin) Clicar(x, y int, botao string, duplo bool) error {
	op := "c"
	if strings.ToLower(botao) == "direito" {
		op = "rc"
	} else if duplo {
		op = "dc"
	}
	_, err := rodar("", "cliclick", fmt.Sprintf("%s:%d,%d", op, x, y))
	return err
}

func (d *driverDarwin) Arrastar(ox, oy, dx, dy int, botao string) error {
	_, err := rodar("", "cliclick", fmt.Sprintf("dd:%d,%d", ox, oy), fmt.Sprintf("du:%d,%d", dx, dy))
	return err
}

func (d *driverDarwin) Rolar(dx, dy int, x, y *int) error {
	if x != nil && y != nil {
		_ = d.Mover(*x, *y)
	}
	return errors.New("rolagem direta requer cliclick/Quartz no macOS")
}

func (d *driverDarwin) Digitar(texto string) error {
	_, err := rodar("", "osascript", "-e", fmt.Sprintf(`tell application "System Events" to keystroke %q`, texto))
	return err
}

func (d *driverDarwin) Tecla(nome string) error {
	_, err := rodar("", "osascript", "-e", fmt.Sprintf(`tell application "System Events" to keystroke %q`, nome))
	return err
}

func (d *driverDarwin) Atalho(teclas []string) error {
	if len(teclas) == 0 {
		return errors.New("atalho vazio")
	}
	ultima := teclas[len(teclas)-1]
	mods := make([]string, 0, len(teclas)-1)
	for _, m := range teclas[:len(teclas)-1] {
		switch strings.ToLower(m) {
		case "super", "cmd", "command":
			mods = append(mods, "command down")
		case "ctrl", "control":
			mods = append(mods, "control down")
		case "alt", "option":
			mods = append(mods, "option down")
		case "shift":
			mods = append(mods, "shift down")
		}
	}
	usando := ""
	if len(mods) > 0 {
		usando = " using {" + strings.Join(mods, ", ") + "}"
	}
	_, err := rodar("", "osascript", "-e", fmt.Sprintf(`tell application "System Events" to keystroke %q%s`, ultima, usando))
	return err
}

func (d *driverDarwin) AbrirApp(nome string) error {
	_, err := rodar("", "open", "-a", nome)
	return err
}

func (d *driverDarwin) IrWorkspace(alvo string) error {
	return errors.New("troca de workspace não suportada no macOS")
}

func (d *driverDarwin) Maximizar() error {
	return errors.New("maximizar nativo não suportado no macOS")
}

func (d *driverDarwin) Redimensionar(largura, altura int) error {
	return errors.New("redimensionar por pixels não suportado no macOS")
}

func (d *driverDarwin) LerClipboard() (string, error) {
	return rodar("", "pbpaste")
}

func (d *driverDarwin) EscreverClipboard(texto string) error {
	_, err := rodar(texto, "pbcopy")
	return err
}
