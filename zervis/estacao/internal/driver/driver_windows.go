//go:build windows

package driver

import (
	"bytes"
	"context"
	"encoding/base64"
	"encoding/json"
	"errors"
	"fmt"
	"os/exec"
	"strings"
	"time"
)

const cmdTimeout = 8 * time.Second

type driverWindows struct{}

// Novo cria o driver nativo Win32/PowerShell para Windows (zero dependências extras).
func Novo() Driver {
	return &driverWindows{}
}

func ps(script string) (string, error) {
	ctx, cancel := context.WithTimeout(context.Background(), cmdTimeout)
	defer cancel()
	cmd := exec.CommandContext(ctx, "powershell.exe", "-NoProfile", "-NonInteractive", "-Command", script)
	var out, errBuf bytes.Buffer
	cmd.Stdout = &out
	cmd.Stderr = &errBuf
	if err := cmd.Run(); err != nil {
		msg := strings.TrimSpace(errBuf.String())
		if msg == "" {
			msg = err.Error()
		}
		return out.String(), fmt.Errorf("powershell: %s", msg)
	}
	return strings.TrimSpace(out.String()), nil
}

func (d *driverWindows) Capacidades() Capacidades {
	w, h := 0, 0
	if out, err := ps(`Add-Type -AssemblyName System.Windows.Forms; $b=[System.Windows.Forms.Screen]::PrimaryScreen.Bounds; "$($b.Width) $($b.Height)"`); err == nil {
		_, _ = fmt.Sscanf(out, "%d %d", &w, &h)
	}
	return Capacidades{
		SO:        "windows",
		Backend:   "win32-powershell",
		Janelas:   true,
		Tela:      true,
		Mouse:     true,
		Teclado:   true,
		Clipboard: true,
		Largura:   w,
		Altura:    h,
	}
}

func (d *driverWindows) ListarJanelas() ([]Janela, error) {
	script := `Get-Process | Where-Object { $_.MainWindowTitle -ne '' } | ForEach-Object { [PSCustomObject]@{ id="$($_.Id)"; app=$_.ProcessName; titulo=$_.MainWindowTitle } } | ConvertTo-Json -Compress`
	out, err := ps(script)
	if err != nil || out == "" {
		return nil, err
	}
	if strings.HasPrefix(out, "{") {
		out = "[" + out + "]"
	}
	var lista []Janela
	if err := json.Unmarshal([]byte(out), &lista); err != nil {
		return nil, err
	}
	return lista, nil
}

func (d *driverWindows) JanelaAtiva() (*Janela, error) {
	janelas, err := d.ListarJanelas()
	if err != nil || len(janelas) == 0 {
		return nil, nil
	}
	j := janelas[0]
	j.Ativa = true
	return &j, nil
}

func (d *driverWindows) FocarJanela(alvo string) (*Janela, error) {
	janelas, err := d.ListarJanelas()
	if err != nil {
		return nil, err
	}
	termo := strings.ToLower(strings.TrimSpace(alvo))
	for i := range janelas {
		j := &janelas[i]
		if strings.ToLower(j.ID) == termo || strings.Contains(strings.ToLower(j.App), termo) || strings.Contains(strings.ToLower(j.Titulo), termo) {
			_, err := ps(fmt.Sprintf(`$w = New-Object -ComObject WScript.Shell; $w.AppActivate(%s) | Out-Null`, j.ID))
			return j, err
		}
	}
	return nil, fmt.Errorf("janela %q não encontrada", alvo)
}

func (d *driverWindows) CapturarTelaBytes(qualidade int) ([]byte, error) {
	script := `Add-Type -AssemblyName System.Windows.Forms,System.Drawing
$b=[System.Windows.Forms.Screen]::PrimaryScreen.Bounds
$bmp=New-Object System.Drawing.Bitmap($b.Width,$b.Height)
$g=[System.Drawing.Graphics]::FromImage($bmp)
$g.CopyFromScreen($b.Location,[System.Drawing.Point]::Empty,$b.Size)
$ms=New-Object System.IO.MemoryStream
$bmp.Save($ms,[System.Drawing.Imaging.ImageFormat]::Jpeg)
[Convert]::ToBase64String($ms.ToArray())`
	out, err := ps(script)
	if err != nil {
		return nil, err
	}
	return base64.StdEncoding.DecodeString(out)
}

func (d *driverWindows) PosicaoCursor() (int, int, bool) {
	out, err := ps(`Add-Type -AssemblyName System.Windows.Forms; $p=[System.Windows.Forms.Cursor]::Position; "$($p.X) $($p.Y)"`)
	if err != nil {
		return 0, 0, false
	}
	var x, y int
	if _, err := fmt.Sscanf(out, "%d %d", &x, &y); err != nil {
		return 0, 0, false
	}
	return x, y, true
}

const win32Mouse = `Add-Type -TypeDefinition 'using System;using System.Runtime.InteropServices;public class ZMouse{[DllImport("user32.dll")]public static extern bool SetCursorPos(int X,int Y);[DllImport("user32.dll")]public static extern void mouse_event(uint f,uint dx,uint dy,uint d,UIntPtr e);}'`

func (d *driverWindows) Mover(x, y int) error {
	_, err := ps(fmt.Sprintf(`%s; [ZMouse]::SetCursorPos(%d,%d) | Out-Null`, win32Mouse, x, y))
	return err
}

func (d *driverWindows) Clicar(x, y int, botao string, duplo bool) error {
	down, up := 0x02, 0x04
	if strings.ToLower(botao) == "direito" {
		down, up = 0x08, 0x10
	}
	clicks := fmt.Sprintf(`[ZMouse]::mouse_event(%d,0,0,0,[UIntPtr]::Zero); [ZMouse]::mouse_event(%d,0,0,0,[UIntPtr]::Zero)`, down, up)
	if duplo {
		clicks = clicks + "; Start-Sleep -Milliseconds 60; " + clicks
	}
	_, err := ps(fmt.Sprintf(`%s; [ZMouse]::SetCursorPos(%d,%d) | Out-Null; %s`, win32Mouse, x, y, clicks))
	return err
}

func (d *driverWindows) Arrastar(ox, oy, dx, dy int, botao string) error {
	down, up := 0x02, 0x04
	if strings.ToLower(botao) == "direito" {
		down, up = 0x08, 0x10
	}
	script := fmt.Sprintf(
		`%s; [ZMouse]::SetCursorPos(%d,%d)|Out-Null; [ZMouse]::mouse_event(%d,0,0,0,[UIntPtr]::Zero); Start-Sleep -Milliseconds 60; [ZMouse]::SetCursorPos(%d,%d)|Out-Null; Start-Sleep -Milliseconds 60; [ZMouse]::mouse_event(%d,0,0,0,[UIntPtr]::Zero)`,
		win32Mouse, ox, oy, down, dx, dy, up,
	)
	_, err := ps(script)
	return err
}

func (d *driverWindows) Rolar(dx, dy int, x, y *int) error {
	if x != nil && y != nil {
		if err := d.Mover(*x, *y); err != nil {
			return err
		}
	}
	delta := dy * 120
	_, err := ps(fmt.Sprintf(`%s; [ZMouse]::mouse_event(0x0800,0,0,%d,[UIntPtr]::Zero)`, win32Mouse, delta))
	return err
}

func (d *driverWindows) Digitar(texto string) error {
	b64 := base64.StdEncoding.EncodeToString([]byte(texto))
	script := fmt.Sprintf(`Add-Type -AssemblyName System.Windows.Forms; $t=[Text.Encoding]::UTF8.GetString([Convert]::FromBase64String('%s')); [System.Windows.Forms.Clipboard]::SetText($t); [System.Windows.Forms.SendKeys]::SendWait('^v')`, b64)
	_, err := ps(script)
	return err
}

func (d *driverWindows) Tecla(nome string) error {
	mapa := map[string]string{
		"return": "{ENTER}", "enter": "{ENTER}", "tab": "{TAB}", "escape": "{ESC}", "esc": "{ESC}",
		"backspace": "{BACKSPACE}", "delete": "{DELETE}", "up": "{UP}", "down": "{DOWN}", "left": "{LEFT}", "right": "{RIGHT}",
	}
	k := mapa[strings.ToLower(nome)]
	if k == "" {
		k = nome
	}
	_, err := ps(fmt.Sprintf(`Add-Type -AssemblyName System.Windows.Forms; [System.Windows.Forms.SendKeys]::SendWait('%s')`, strings.ReplaceAll(k, "'", "''")))
	return err
}

func (d *driverWindows) Atalho(teclas []string) error {
	if len(teclas) == 0 {
		return errors.New("atalho vazio")
	}
	var prefixo strings.Builder
	for _, m := range teclas[:len(teclas)-1] {
		switch strings.ToLower(m) {
		case "ctrl", "control":
			prefixo.WriteString("^")
		case "alt":
			prefixo.WriteString("%")
		case "shift":
			prefixo.WriteString("+")
		}
	}
	ultima := strings.ToLower(teclas[len(teclas)-1])
	_, err := ps(fmt.Sprintf(`Add-Type -AssemblyName System.Windows.Forms; [System.Windows.Forms.SendKeys]::SendWait('%s%s')`, prefixo.String(), ultima))
	return err
}

func (d *driverWindows) AbrirApp(nome string) error {
	_, err := ps(fmt.Sprintf(`Start-Process '%s'`, strings.ReplaceAll(nome, "'", "''")))
	return err
}

func (d *driverWindows) IrWorkspace(alvo string) error {
	return errors.New("troca de workspace não suportada no Windows")
}

func (d *driverWindows) Maximizar() error {
	_, err := ps(`Add-Type -AssemblyName System.Windows.Forms; [System.Windows.Forms.SendKeys]::SendWait('% x')`)
	return err
}

func (d *driverWindows) Redimensionar(largura, altura int) error {
	return errors.New("redimensionar por pixels não suportado no Windows")
}

func (d *driverWindows) LerClipboard() (string, error) {
	return ps(`Get-Clipboard`)
}

func (d *driverWindows) EscreverClipboard(texto string) error {
	b64 := base64.StdEncoding.EncodeToString([]byte(texto))
	_, err := ps(fmt.Sprintf(`Set-Clipboard -Value ([Text.Encoding]::UTF8.GetString([Convert]::FromBase64String('%s')))`, b64))
	return err
}
