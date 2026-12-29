//go:build darwin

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

type driverDarwin struct{}

// Novo cria o driver nativo para macOS usando CoreGraphics/AppKit via JXA (osascript -l JavaScript),
// screencapture e pbcopy/pbpaste — zero cliclick e calibrado para telas Retina 2x.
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

// jxa executa um script JavaScript for Automation (JXA) embutido no macOS com acesso direto a
// CoreGraphics e AppKit via bridge ObjC, sem nenhuma dependência externa.
func jxa(script string) (string, error) {
	return rodar("", "osascript", "-l", "JavaScript", "-e", script)
}

func (d *driverDarwin) dimensoesTela() (int, int, float64) {
	out, err := jxa(`ObjC.import('AppKit');
var s = $.NSScreen.mainScreen;
var f = s.frame;
var sc = s.backingScaleFactor;
Math.round(f.size.width) + ' ' + Math.round(f.size.height) + ' ' + sc;`)
	if err != nil {
		return 0, 0, 1.0
	}
	var w, h int
	var sc float64
	if _, err := fmt.Sscanf(out, "%d %d %f", &w, &h, &sc); err != nil {
		return 0, 0, 1.0
	}
	if sc <= 0 {
		sc = 1.0
	}
	return w, h, sc
}

func (d *driverDarwin) Capacidades() Capacidades {
	w, h, _ := d.dimensoesTela()
	temOSA := tem("osascript")
	return Capacidades{
		SO:        "macos",
		Backend:   "coregraphics-jxa",
		Janelas:   temOSA,
		Tela:      tem("screencapture"),
		Mouse:     temOSA,
		Teclado:   temOSA,
		Clipboard: tem("pbcopy") && tem("pbpaste"),
		Largura:   w,
		Altura:    h,
	}
}

func (d *driverDarwin) ListarJanelas() ([]Janela, error) {
	script := `var se = Application('System Events');
var procs = se.applicationProcesses.whose({backgroundOnly: false})();
var res = [];
var idx = 0;
for (var i = 0; i < procs.length; i++) {
  var p = procs[i];
  var pname = '';
  var front = false;
  try { pname = p.name(); front = p.frontmost(); } catch (e) { continue; }
  var wins = [];
  try { wins = p.windows(); } catch (e) { continue; }
  for (var j = 0; j < wins.length; j++) {
    var w = wins[j];
    var title = '';
    var pos = [0, 0];
    var sz = [0, 0];
    try { title = String(w.name() || ''); } catch (e) {}
    try { pos = w.position(); sz = w.size(); } catch (e) {}
    idx++;
    res.push({
      id: 'mac-' + idx,
      app: pname,
      titulo: title,
      x: Math.round(pos[0] || 0),
      y: Math.round(pos[1] || 0),
      largura: Math.round(sz[0] || 0),
      altura: Math.round(sz[1] || 0),
      ativa: front && j === 0
    });
  }
}
JSON.stringify(res);`
	out, err := jxa(script)
	if err != nil {
		return nil, err
	}
	return parseJanelasMacJSON(out)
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
		if strings.ToLower(j.ID) == termo ||
			strings.Contains(strings.ToLower(j.App), termo) ||
			strings.Contains(strings.ToLower(j.Titulo), termo) {
			appJSON, _ := json.Marshal(j.App)
			script := fmt.Sprintf(`var se = Application('System Events');
var p = se.applicationProcesses.byName(%s);
p.frontmost = true;`, string(appJSON))
			if _, err := jxa(script); err != nil {
				return nil, err
			}
			j.Ativa = true
			return j, nil
		}
	}
	return nil, fmt.Errorf("janela %q não encontrada", alvo)
}

// CapturarTelaBytes captura a tela com screencapture e normaliza Retina 2x para pontos lógicos
// (1:1 com coordenadas CGEvent), garantindo precisão de clique em telas Retina e não-Retina.
func (d *driverDarwin) CapturarTelaBytes(qualidade int) ([]byte, error) {
	tmp := filepath.Join(os.TempDir(), fmt.Sprintf("zervis-estacao-%d.jpg", time.Now().UnixNano()))
	defer os.Remove(tmp)
	if _, err := rodar("", "screencapture", "-x", "-t", "jpg", tmp); err != nil {
		return nil, err
	}
	raw, err := os.ReadFile(tmp)
	if err != nil {
		return nil, err
	}
	w, h, _ := d.dimensoesTela()
	return converterParaJPEG(raw, w, h, qualidade)
}

func (d *driverDarwin) PosicaoCursor() (int, int, bool) {
	out, err := jxa(`ObjC.import('AppKit');
var p = $.NSEvent.mouseLocation;
var h = $.NSScreen.mainScreen.frame.size.height;
Math.round(p.x) + ' ' + Math.round(h - p.y);`)
	if err != nil {
		return 0, 0, false
	}
	var x, y int
	if _, err := fmt.Sscanf(out, "%d %d", &x, &y); err != nil {
		return 0, 0, false
	}
	return x, y, true
}

func eventosBotaoMac(botao string) (down, up, drag, btn int) {
	switch strings.ToLower(strings.TrimSpace(botao)) {
	case "direito", "right":
		return 3, 4, 7, 1 // kCGEventRightMouseDown/Up/Dragged, kCGMouseButtonRight
	case "meio", "middle":
		return 25, 26, 27, 2 // kCGEventOtherMouseDown/Up/Dragged, kCGMouseButtonCenter
	default:
		return 1, 2, 6, 0 // kCGEventLeftMouseDown/Up/Dragged, kCGMouseButtonLeft
	}
}

func (d *driverDarwin) Mover(x, y int) error {
	script := fmt.Sprintf(`ObjC.import('CoreGraphics');
var ev = $.CGEventCreateMouseEvent(null, 5, {x: %d, y: %d}, 0);
$.CGEventPost(0, ev);`, x, y)
	_, err := jxa(script)
	return err
}

func (d *driverDarwin) Clicar(x, y int, botao string, duplo bool) error {
	down, up, _, btn := eventosBotaoMac(botao)
	vezes := 1
	if duplo {
		vezes = 2
	}
	script := fmt.Sprintf(`ObjC.import('CoreGraphics');
var pt = {x: %d, y: %d};
var mv = $.CGEventCreateMouseEvent(null, 5, pt, 0);
$.CGEventPost(0, mv);
for (var c = 1; c <= %d; c++) {
  var dn = $.CGEventCreateMouseEvent(null, %d, pt, %d);
  $.CGEventSetIntegerValueField(dn, 1, c);
  $.CGEventPost(0, dn);
  var up = $.CGEventCreateMouseEvent(null, %d, pt, %d);
  $.CGEventSetIntegerValueField(up, 1, c);
  $.CGEventPost(0, up);
  if (c < %d) { delay(0.055); }
}`, x, y, vezes, down, btn, up, btn, vezes)
	_, err := jxa(script)
	return err
}

func (d *driverDarwin) Arrastar(ox, oy, dx, dy int, botao string) error {
	down, up, drag, btn := eventosBotaoMac(botao)
	script := fmt.Sprintf(`ObjC.import('CoreGraphics');
var ox = %d, oy = %d, dx = %d, dy = %d;
$.CGEventPost(0, $.CGEventCreateMouseEvent(null, 5, {x: ox, y: oy}, 0));
$.CGEventPost(0, $.CGEventCreateMouseEvent(null, %d, {x: ox, y: oy}, %d));
delay(0.045);
var passos = 6;
for (var i = 1; i <= passos; i++) {
  var px = Math.round(ox + (dx - ox) * i / passos);
  var py = Math.round(oy + (dy - oy) * i / passos);
  $.CGEventPost(0, $.CGEventCreateMouseEvent(null, %d, {x: px, y: py}, %d));
  delay(0.018);
}
$.CGEventPost(0, $.CGEventCreateMouseEvent(null, %d, {x: dx, y: dy}, %d));`,
		ox, oy, dx, dy, down, btn, drag, btn, up, btn)
	_, err := jxa(script)
	return err
}

func (d *driverDarwin) Rolar(dx, dy int, x, y *int) error {
	mover := ""
	if x != nil && y != nil {
		mover = fmt.Sprintf(`$.CGEventPost(0, $.CGEventCreateMouseEvent(null, 5, {x: %d, y: %d}, 0));`, *x, *y)
	}
	script := fmt.Sprintf(`ObjC.import('CoreGraphics');
%s
var ev = $.CGEventCreateScrollWheelEvent2(null, 1, 2, %d, %d, 0);
$.CGEventPost(0, ev);`, mover, dy, dx)
	_, err := jxa(script)
	return err
}

func (d *driverDarwin) Digitar(texto string) error {
	if texto == "" {
		return nil
	}
	raw, _ := json.Marshal(texto)
	// Usa CGEventKeyboardSetUnicodeString via CoreGraphics: suporta acentos PT-BR/Unicode
	// sem sobrescrever a área de transferência do usuário.
	script := fmt.Sprintf(`ObjC.import('CoreGraphics');
var s = %s;
for (var i = 0; i < s.length; i++) {
  var u16 = new Uint16Array([s.charCodeAt(i)]);
  var dn = $.CGEventCreateKeyboardEvent(null, 0, true);
  $.CGEventKeyboardSetUnicodeString(dn, 1, u16);
  $.CGEventPost(0, dn);
  var up = $.CGEventCreateKeyboardEvent(null, 0, false);
  $.CGEventKeyboardSetUnicodeString(up, 1, u16);
  $.CGEventPost(0, up);
}`, string(raw))
	if _, err := jxa(script); err == nil {
		return nil
	}
	// Fallback seguro via System Events keystroke caso o bridge Uint16Array varie na versão do macOS.
	_, err := rodar("", "osascript", "-e", fmt.Sprintf(`tell application "System Events" to keystroke %q`, texto))
	return err
}

func (d *driverDarwin) Tecla(nome string) error {
	cod, ok := codigoTeclaMac(nome)
	if !ok {
		return d.Digitar(nome)
	}
	script := fmt.Sprintf(`ObjC.import('CoreGraphics');
var dn = $.CGEventCreateKeyboardEvent(null, %d, true);
$.CGEventPost(0, dn);
var up = $.CGEventCreateKeyboardEvent(null, %d, false);
$.CGEventPost(0, up);`, cod, cod)
	_, err := jxa(script)
	return err
}

func (d *driverDarwin) Atalho(teclas []string) error {
	if len(teclas) == 0 {
		return errors.New("atalho vazio")
	}
	var flags uint64
	for _, m := range teclas[:len(teclas)-1] {
		f, ok := modFlagMac(m)
		if !ok {
			return fmt.Errorf("modificador %q desconhecido no macOS", m)
		}
		flags |= f
	}
	ultima := teclas[len(teclas)-1]
	cod, ok := codigoTeclaMac(ultima)
	if !ok {
		return fmt.Errorf("tecla %q não mapeada no macOS", ultima)
	}
	script := fmt.Sprintf(`ObjC.import('CoreGraphics');
var fl = %s;
var dn = $.CGEventCreateKeyboardEvent(null, %d, true);
$.CGEventSetFlags(dn, fl);
$.CGEventPost(0, dn);
var up = $.CGEventCreateKeyboardEvent(null, %d, false);
$.CGEventSetFlags(up, fl);
$.CGEventPost(0, up);`, strconv.FormatUint(flags, 10), cod, cod)
	_, err := jxa(script)
	return err
}

func (d *driverDarwin) AbrirApp(nome string) error {
	_, err := rodar("", "open", "-a", nome)
	return err
}

func (d *driverDarwin) IrWorkspace(alvo string) error {
	switch strings.ToLower(strings.TrimSpace(alvo)) {
	case "esquerda", "anterior", "-1":
		return d.Atalho([]string{"ctrl", "left"})
	case "direita", "proxima", "próxima", "+1":
		return d.Atalho([]string{"ctrl", "right"})
	default:
		return errors.New("no macOS use esquerda/anterior (-1) ou direita/próxima (+1) para trocar de Space")
	}
}

func (d *driverDarwin) Maximizar() error {
	script := `ObjC.import('AppKit');
var vf = $.NSScreen.mainScreen.visibleFrame;
var sf = $.NSScreen.mainScreen.frame;
var x = Math.round(vf.origin.x);
var y = Math.round(sf.size.height - (vf.origin.y + vf.size.height));
var w = Math.round(vf.size.width);
var h = Math.round(vf.size.height);
var se = Application('System Events');
var p = se.applicationProcesses.whose({frontmost: true})[0];
var win = p.windows[0];
win.position = [x, y];
win.size = [w, h];`
	_, err := jxa(script)
	return err
}

func (d *driverDarwin) Redimensionar(largura, altura int) error {
	if largura < 320 {
		largura = 320
	} else if largura > 3840 {
		largura = 3840
	}
	if altura < 240 {
		altura = 240
	} else if altura > 2160 {
		altura = 2160
	}
	script := fmt.Sprintf(`var se = Application('System Events');
var p = se.applicationProcesses.whose({frontmost: true})[0];
p.windows[0].size = [%d, %d];`, largura, altura)
	_, err := jxa(script)
	return err
}

func (d *driverDarwin) LerClipboard() (string, error) {
	return rodar("", "pbpaste")
}

func (d *driverDarwin) EscreverClipboard(texto string) error {
	_, err := rodar(texto, "pbcopy")
	return err
}
