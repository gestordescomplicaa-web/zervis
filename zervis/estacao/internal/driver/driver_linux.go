//go:build linux

package driver

import (
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"os"
	"os/exec"
	"path/filepath"
	"strconv"
	"strings"
	"time"
)

const cmdTimeout = 8 * time.Second

type driverLinux struct {
	hyprland bool
	wayland  bool
}

// Novo detecta automaticamente Wayland/Hyprland ou X11 no Linux.
func Novo() Driver {
	_, temHypr := exec.LookPath("hyprctl")
	hypr := temHypr == nil && os.Getenv("HYPRLAND_INSTANCE_SIGNATURE") != ""
	wayland := hypr || os.Getenv("WAYLAND_DISPLAY") != ""
	return &driverLinux{hyprland: hypr, wayland: wayland}
}

func tem(bin string) bool {
	_, err := exec.LookPath(bin)
	return err == nil
}

func rodar(entrada string, nome string, args ...string) (string, error) {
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
	return out.String(), nil
}

func rodarBytes(nome string, args ...string) ([]byte, error) {
	ctx, cancel := context.WithTimeout(context.Background(), cmdTimeout)
	defer cancel()
	cmd := exec.CommandContext(ctx, nome, args...)
	var out, errBuf bytes.Buffer
	cmd.Stdout = &out
	cmd.Stderr = &errBuf
	if err := cmd.Run(); err != nil {
		msg := strings.TrimSpace(errBuf.String())
		if msg == "" {
			msg = err.Error()
		}
		return nil, fmt.Errorf("%s: %s", nome, msg)
	}
	return out.Bytes(), nil
}

func (d *driverLinux) dimensoesMonitor() (int, int) {
	if !d.hyprland {
		return 0, 0
	}
	out, err := rodar("", "hyprctl", "-j", "monitors")
	if err != nil {
		return 0, 0
	}
	var mons []struct {
		Width   int     `json:"width"`
		Height  int     `json:"height"`
		Scale   float64 `json:"scale"`
		Focused bool    `json:"focused"`
	}
	if err := json.Unmarshal([]byte(out), &mons); err != nil || len(mons) == 0 {
		return 0, 0
	}
	escolhido := mons[0]
	for _, m := range mons {
		if m.Focused {
			escolhido = m
			break
		}
	}
	if escolhido.Scale <= 0 {
		escolhido.Scale = 1
	}
	return int(float64(escolhido.Width) / escolhido.Scale), int(float64(escolhido.Height) / escolhido.Scale)
}

func (d *driverLinux) Capacidades() Capacidades {
	w, h := d.dimensoesMonitor()
	if d.wayland {
		backend := "wayland"
		if d.hyprland {
			backend = "hyprland"
		}
		return Capacidades{
			SO:        "linux",
			Backend:   backend,
			Janelas:   d.hyprland,
			Tela:      tem("grim"),
			Mouse:     tem("ydotool"),
			Teclado:   tem("wtype") || tem("ydotool"),
			Clipboard: tem("wl-copy") && tem("wl-paste"),
			Largura:   w,
			Altura:    h,
		}
	}
	return Capacidades{
		SO:        "linux",
		Backend:   "x11",
		Janelas:   tem("wmctrl") || tem("xdotool"),
		Tela:      tem("scrot") || tem("import"),
		Mouse:     tem("xdotool"),
		Teclado:   tem("xdotool"),
		Clipboard: tem("xclip") || tem("xsel"),
		Largura:   w,
		Altura:    h,
	}
}

func (d *driverLinux) ListarJanelas() ([]Janela, error) {
	if d.hyprland {
		out, err := rodar("", "hyprctl", "-j", "clients")
		if err != nil {
			return nil, err
		}
		ativa, _ := d.JanelaAtiva()
		idAtiva := ""
		if ativa != nil {
			idAtiva = ativa.ID
		}
		var clientes []struct {
			Address   string `json:"address"`
			Class     string `json:"class"`
			Title     string `json:"title"`
			At        []int  `json:"at"`
			Size      []int  `json:"size"`
			Workspace struct {
				Name string `json:"name"`
			} `json:"workspace"`
		}
		if err := json.Unmarshal([]byte(out), &clientes); err != nil {
			return nil, err
		}
		res := make([]Janela, 0, len(clientes))
		for _, c := range clientes {
			x, y, w, h := 0, 0, 0, 0
			if len(c.At) == 2 {
				x, y = c.At[0], c.At[1]
			}
			if len(c.Size) == 2 {
				w, h = c.Size[0], c.Size[1]
			}
			res = append(res, Janela{
				ID:        c.Address,
				App:       c.Class,
				Titulo:    c.Title,
				X:         x,
				Y:         y,
				Largura:   w,
				Altura:    h,
				Ativa:     c.Address == idAtiva,
				Workspace: c.Workspace.Name,
			})
		}
		return res, nil
	}
	if tem("wmctrl") {
		out, err := rodar("", "wmctrl", "-lx")
		if err != nil {
			return nil, err
		}
		var res []Janela
		for _, linha := range strings.Split(strings.TrimSpace(out), "\n") {
			campos := strings.Fields(linha)
			if len(campos) < 5 {
				continue
			}
			res = append(res, Janela{
				ID:     campos[0],
				App:    campos[2],
				Titulo: strings.Join(campos[4:], " "),
			})
		}
		return res, nil
	}
	return nil, errors.New("sem backend de janelas disponível")
}

func (d *driverLinux) JanelaAtiva() (*Janela, error) {
	if !d.hyprland {
		return nil, nil
	}
	out, err := rodar("", "hyprctl", "-j", "activewindow")
	if err != nil {
		return nil, nil
	}
	var c struct {
		Address string `json:"address"`
		Class   string `json:"class"`
		Title   string `json:"title"`
		At      []int  `json:"at"`
		Size    []int  `json:"size"`
	}
	if err := json.Unmarshal([]byte(out), &c); err != nil || c.Address == "" {
		return nil, nil
	}
	j := &Janela{ID: c.Address, App: c.Class, Titulo: c.Title, Ativa: true}
	if len(c.At) == 2 {
		j.X, j.Y = c.At[0], c.At[1]
	}
	if len(c.Size) == 2 {
		j.Largura, j.Altura = c.Size[0], c.Size[1]
	}
	return j, nil
}

func (d *driverLinux) FocarJanela(alvo string) (*Janela, error) {
	janelas, err := d.ListarJanelas()
	if err != nil {
		return nil, err
	}
	termo := strings.ToLower(strings.TrimSpace(alvo))
	var escolhida *Janela
	for i := range janelas {
		j := &janelas[i]
		if strings.ToLower(j.ID) == termo || strings.Contains(strings.ToLower(j.App), termo) || strings.Contains(strings.ToLower(j.Titulo), termo) {
			escolhida = j
			break
		}
	}
	if escolhida == nil {
		return nil, fmt.Errorf("janela %q não encontrada", alvo)
	}
	if d.hyprland {
		if _, err := rodar("", "hyprctl", "dispatch", "focuswindow", "address:"+escolhida.ID); err != nil {
			return nil, err
		}
		return escolhida, nil
	}
	_, err = rodar("", "wmctrl", "-i", "-a", escolhida.ID)
	return escolhida, err
}

func (d *driverLinux) CapturarTelaBytes(qualidade int) ([]byte, error) {
	if qualidade < 30 || qualidade > 95 {
		qualidade = 75
	}
	if d.wayland {
		return rodarBytes("grim", "-t", "jpeg", "-q", strconv.Itoa(qualidade), "-")
	}
	tmp := filepath.Join(os.TempDir(), fmt.Sprintf("zervis-estacao-%d.jpg", time.Now().UnixNano()))
	defer os.Remove(tmp)
	if _, err := rodar("", "scrot", "-q", strconv.Itoa(qualidade), tmp); err != nil {
		return nil, err
	}
	return os.ReadFile(tmp)
}

func (d *driverLinux) PosicaoCursor() (int, int, bool) {
	if d.hyprland {
		out, err := rodar("", "hyprctl", "cursorpos")
		if err == nil {
			partes := strings.Split(strings.TrimSpace(out), ",")
			if len(partes) == 2 {
				x, err1 := strconv.Atoi(strings.TrimSpace(partes[0]))
				y, err2 := strconv.Atoi(strings.TrimSpace(partes[1]))
				if err1 == nil && err2 == nil {
					return x, y, true
				}
			}
		}
	}
	return 0, 0, false
}

func (d *driverLinux) Mover(x, y int) error {
	if d.hyprland {
		if _, err := rodar("", "hyprctl", "dispatch", "hl.dsp.cursor.move", fmt.Sprintf("%d %d", x, y)); err == nil {
			return nil
		}
		_, err := rodar("", "hyprctl", "dispatch", "movecursor", strconv.Itoa(x), strconv.Itoa(y))
		return err
	}
	if d.wayland {
		_, err := rodar("", "ydotool", "mousemove", "--absolute", "-x", strconv.Itoa(x), "-y", strconv.Itoa(y))
		return err
	}
	_, err := rodar("", "xdotool", "mousemove", strconv.Itoa(x), strconv.Itoa(y))
	return err
}

func botaoYdotool(botao string) (clique, baixo, cima string) {
	switch strings.ToLower(botao) {
	case "direito", "right":
		return "0xC1", "0x41", "0x81"
	case "meio", "middle":
		return "0xC2", "0x42", "0x82"
	default:
		return "0xC0", "0x40", "0x80"
	}
}

func (d *driverLinux) Clicar(x, y int, botao string, duplo bool) error {
	if err := d.Mover(x, y); err != nil {
		return err
	}
	if d.wayland {
		cod, _, _ := botaoYdotool(botao)
		vezes := 1
		if duplo {
			vezes = 2
		}
		for i := 0; i < vezes; i++ {
			if _, err := rodar("", "ydotool", "click", cod); err != nil {
				return err
			}
			if duplo && i == 0 {
				time.Sleep(60 * time.Millisecond)
			}
		}
		return nil
	}
	btn := "1"
	if strings.ToLower(botao) == "direito" {
		btn = "3"
	}
	if duplo {
		_, err := rodar("", "xdotool", "click", "--repeat", "2", btn)
		return err
	}
	_, err := rodar("", "xdotool", "click", btn)
	return err
}

func (d *driverLinux) Arrastar(ox, oy, dx, dy int, botao string) error {
	if err := d.Mover(ox, oy); err != nil {
		return err
	}
	if d.wayland {
		_, baixo, cima := botaoYdotool(botao)
		if _, err := rodar("", "ydotool", "click", baixo); err != nil {
			return err
		}
		defer func() { _, _ = rodar("", "ydotool", "click", cima) }()
		time.Sleep(45 * time.Millisecond)
		passos := 6
		prevX, prevY := ox, oy
		for i := 1; i <= passos; i++ {
			px := ox + (dx-ox)*i/passos
			py := oy + (dy-oy)*i/passos
			if _, err := rodar("", "ydotool", "mousemove", "-x", strconv.Itoa(px-prevX), "-y", strconv.Itoa(py-prevY)); err != nil {
				_ = d.Mover(px, py)
			}
			prevX, prevY = px, py
			time.Sleep(18 * time.Millisecond)
		}
		return nil
	}
	_, err := rodar("", "xdotool", "mousedown", "1", "mousemove", strconv.Itoa(dx), strconv.Itoa(dy), "mouseup", "1")
	return err
}

func (d *driverLinux) Rolar(dx, dy int, x, y *int) error {
	if x != nil && y != nil {
		if err := d.Mover(*x, *y); err != nil {
			return err
		}
	}
	if d.wayland {
		_, err := rodar("", "ydotool", "mousemove", "-w", "-x", strconv.Itoa(dx), "-y", strconv.Itoa(dy))
		return err
	}
	btn := "5"
	if dy > 0 {
		btn = "4"
	}
	_, err := rodar("", "xdotool", "click", btn)
	return err
}

func (d *driverLinux) Digitar(texto string) error {
	if d.wayland {
		_, err := rodar("", "wtype", "--", texto)
		return err
	}
	_, err := rodar("", "xdotool", "type", "--clearmodifiers", "--", texto)
	return err
}

func (d *driverLinux) Tecla(nome string) error {
	if d.wayland {
		_, err := rodar("", "wtype", "-k", nome)
		return err
	}
	_, err := rodar("", "xdotool", "key", nome)
	return err
}

func (d *driverLinux) Atalho(teclas []string) error {
	if len(teclas) == 0 {
		return errors.New("atalho vazio")
	}
	if d.wayland {
		args := make([]string, 0, len(teclas)*2+2)
		mods := teclas[:len(teclas)-1]
		ultima := teclas[len(teclas)-1]
		for _, m := range mods {
			args = append(args, "-M", strings.ToLower(m))
		}
		args = append(args, "-k", ultima)
		for i := len(mods) - 1; i >= 0; i-- {
			args = append(args, "-m", strings.ToLower(mods[i]))
		}
		_, err := rodar("", "wtype", args...)
		return err
	}
	_, err := rodar("", "xdotool", "key", strings.Join(teclas, "+"))
	return err
}

func (d *driverLinux) AbrirApp(nome string) error {
	if d.hyprland {
		_, err := rodar("", "hyprctl", "dispatch", "exec", nome)
		return err
	}
	cmd := exec.Command(nome)
	return cmd.Start()
}

func (d *driverLinux) IrWorkspace(alvo string) error {
	if d.hyprland {
		_, err := rodar("", "hyprctl", "dispatch", "workspace", alvo)
		return err
	}
	return errors.New("troca de workspace suportada apenas no Hyprland")
}

func (d *driverLinux) Maximizar() error {
	if !d.hyprland {
		return errors.New("maximizar nativo suportado apenas no Hyprland")
	}
	if _, err := rodar("", "hyprctl", "dispatch", "hl.dsp.window.fullscreen", "1"); err == nil {
		return nil
	}
	_, err := rodar("", "hyprctl", "dispatch", "fullscreen", "1")
	return err
}

func (d *driverLinux) Redimensionar(largura, altura int) error {
	if !d.hyprland {
		return errors.New("redimensionar nativo suportado apenas no Hyprland")
	}
	alvo := fmt.Sprintf("exact %d %d", largura, altura)
	if _, err := rodar("", "hyprctl", "dispatch", "hl.dsp.window.resize", alvo); err == nil {
		_, _ = rodar("", "hyprctl", "dispatch", "hl.dsp.window.center")
		return nil
	}
	if _, err := rodar("", "hyprctl", "dispatch", "resizeactive", "exact", strconv.Itoa(largura), strconv.Itoa(altura)); err != nil {
		return err
	}
	_, _ = rodar("", "hyprctl", "dispatch", "centerwindow")
	return nil
}

func (d *driverLinux) LerClipboard() (string, error) {
	if d.wayland {
		return rodar("", "wl-paste", "--no-newline")
	}
	return rodar("", "xclip", "-o", "-selection", "clipboard")
}

func (d *driverLinux) EscreverClipboard(texto string) error {
	if d.wayland {
		_, err := rodar(texto, "wl-copy")
		return err
	}
	_, err := rodar(texto, "xclip", "-i", "-selection", "clipboard")
	return err
}
