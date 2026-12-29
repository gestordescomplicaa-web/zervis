//go:build windows

package driver

import (
	"errors"
	"fmt"
	"path/filepath"
	"strings"
	"syscall"
	"time"
	"unicode/utf16"
	"unsafe"
)

var (
	user32   = syscall.NewLazyDLL("user32.dll")
	gdi32    = syscall.NewLazyDLL("gdi32.dll")
	shcore   = syscall.NewLazyDLL("shcore.dll")
	kernel32 = syscall.NewLazyDLL("kernel32.dll")
	shell32  = syscall.NewLazyDLL("shell32.dll")

	procSetProcessDpiAwarenessContext = user32.NewProc("SetProcessDpiAwarenessContext")
	procSetProcessDPIAware            = user32.NewProc("SetProcessDPIAware")
	procSetProcessDpiAwareness        = shcore.NewProc("SetProcessDpiAwareness")

	procGetSystemMetrics        = user32.NewProc("GetSystemMetrics")
	procGetDC                   = user32.NewProc("GetDC")
	procReleaseDC               = user32.NewProc("ReleaseDC")
	procGetCursorPos            = user32.NewProc("GetCursorPos")
	procSetCursorPos            = user32.NewProc("SetCursorPos")
	procSendInput               = user32.NewProc("SendInput")
	procGetForegroundWindow     = user32.NewProc("GetForegroundWindow")
	procSetForegroundWindow     = user32.NewProc("SetForegroundWindow")
	procShowWindow              = user32.NewProc("ShowWindow")
	procIsIconic                = user32.NewProc("IsIconic")
	procIsWindowVisible         = user32.NewProc("IsWindowVisible")
	procGetWindowTextW          = user32.NewProc("GetWindowTextW")
	procGetWindowTextLengthW    = user32.NewProc("GetWindowTextLengthW")
	procGetWindowRect           = user32.NewProc("GetWindowRect")
	procSetWindowPos            = user32.NewProc("SetWindowPos")
	procEnumWindows             = user32.NewProc("EnumWindows")
	procGetWindowThreadProcessI = user32.NewProc("GetWindowThreadProcessId")

	procOpenClipboard    = user32.NewProc("OpenClipboard")
	procCloseClipboard   = user32.NewProc("CloseClipboard")
	procEmptyClipboard   = user32.NewProc("EmptyClipboard")
	procGetClipboardData = user32.NewProc("GetClipboardData")
	procSetClipboardData = user32.NewProc("SetClipboardData")

	procCreateCompatibleDC     = gdi32.NewProc("CreateCompatibleDC")
	procCreateCompatibleBitmap = gdi32.NewProc("CreateCompatibleBitmap")
	procSelectObject           = gdi32.NewProc("SelectObject")
	procBitBlt                 = gdi32.NewProc("BitBlt")
	procGetDIBits              = gdi32.NewProc("GetDIBits")
	procDeleteObject           = gdi32.NewProc("DeleteObject")
	procDeleteDC               = gdi32.NewProc("DeleteDC")

	procOpenProcess               = kernel32.NewProc("OpenProcess")
	procCloseHandle               = kernel32.NewProc("CloseHandle")
	procQueryFullProcessImageName = kernel32.NewProc("QueryFullProcessImageNameW")
	procGlobalAlloc               = kernel32.NewProc("GlobalAlloc")
	procGlobalFree                = kernel32.NewProc("GlobalFree")
	procGlobalLock                = kernel32.NewProc("GlobalLock")
	procGlobalUnlock              = kernel32.NewProc("GlobalUnlock")
	procGlobalSize                = kernel32.NewProc("GlobalSize")
	procRtlMoveMemory             = kernel32.NewProc("RtlMoveMemory")

	procShellExecuteW = shell32.NewProc("ShellExecuteW")
)

const (
	smCXScreen = 0
	smCYScreen = 1

	srcCopy       = 0x00CC0020
	dibRGBColors  = 0
	biRGB         = 0
	inputMouse    = 0
	inputKeyboard = 1

	mouseEventLeftDown   = 0x0002
	mouseEventLeftUp     = 0x0004
	mouseEventRightDown  = 0x0008
	mouseEventRightUp    = 0x0010
	mouseEventMiddleDown = 0x0020
	mouseEventMiddleUp   = 0x0040
	mouseEventWheel      = 0x0800
	mouseEventHWheel     = 0x01000

	keyEventKeyUp   = 0x0002
	keyEventUnicode = 0x0004

	swMaximize   = 3
	swShowNormal = 1
	swRestore    = 9

	swpNoZOrder   = 0x0004
	swpShowWindow = 0x0040

	cfUnicodeText = 13
	gmemMoveable  = 0x0002

	processQueryLimitedInfo = 0x1000
)

type winPoint struct {
	X int32
	Y int32
}

type winRect struct {
	Left   int32
	Top    int32
	Right  int32
	Bottom int32
}

type bitmapInfoHeader struct {
	BiSize          uint32
	BiWidth         int32
	BiHeight        int32
	BiPlanes        uint16
	BiBitCount      uint16
	BiCompression   uint32
	BiSizeImage     uint32
	BiXPelsPerMeter int32
	BiYPelsPerMeter int32
	BiClrUsed       uint32
	BiClrImportant  uint32
}

// Layout ABI Win32 x64 (40 bytes) para SendInput com MOUSEINPUT.
type winMouseInput struct {
	Type        uint32
	_           uint32
	Dx          int32
	Dy          int32
	MouseData   uint32
	DwFlags     uint32
	Time        uint32
	_           uint32
	DwExtraInfo uintptr
}

// Layout ABI Win32 x64 (40 bytes) para SendInput com KEYBDINPUT.
type winKeybdInput struct {
	Type        uint32
	_           uint32
	WVk         uint16
	WScan       uint16
	DwFlags     uint32
	Time        uint32
	_           uint32
	DwExtraInfo uintptr
	_           [8]byte
}

// Garante em tempo de compilação que ambas structs batem exatamente com sizeof(INPUT) no Win64.
var (
	_ [40]byte = [unsafe.Sizeof(winMouseInput{})]byte{}
	_ [40]byte = [unsafe.Sizeof(winKeybdInput{})]byte{}
)

type driverWindows struct{}

// Novo ativa DPIAware Per-Monitor V2 e devolve o driver nativo Win32 (zero PowerShell).
func Novo() Driver {
	ativarDPIAware()
	return &driverWindows{}
}

func ativarDPIAware() {
	// DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2 = (DPI_AWARENESS_CONTEXT)-4
	if procSetProcessDpiAwarenessContext.Find() == nil {
		r, _, _ := procSetProcessDpiAwarenessContext.Call(^uintptr(3))
		if r != 0 {
			return
		}
	}
	if procSetProcessDpiAwareness.Find() == nil {
		r, _, _ := procSetProcessDpiAwareness.Call(2) // PROCESS_PER_MONITOR_DPI_AWARE
		if r == 0 {
			return
		}
	}
	if procSetProcessDPIAware.Find() == nil {
		_, _, _ = procSetProcessDPIAware.Call()
	}
}

func (d *driverWindows) dimensoesTela() (int, int) {
	w, _, _ := procGetSystemMetrics.Call(smCXScreen)
	h, _, _ := procGetSystemMetrics.Call(smCYScreen)
	return int(w), int(h)
}

func (d *driverWindows) Capacidades() Capacidades {
	w, h := d.dimensoesTela()
	return Capacidades{
		SO:        "windows",
		Backend:   "win32-nativo",
		Janelas:   true,
		Tela:      w > 0 && h > 0,
		Mouse:     true,
		Teclado:   true,
		Clipboard: true,
		Largura:   w,
		Altura:    h,
	}
}

func tituloJanela(hwnd uintptr) string {
	n, _, _ := procGetWindowTextLengthW.Call(hwnd)
	if n == 0 {
		return ""
	}
	buf := make([]uint16, n+1)
	lido, _, _ := procGetWindowTextW.Call(hwnd, uintptr(unsafe.Pointer(&buf[0])), uintptr(len(buf)))
	if lido == 0 {
		return ""
	}
	return syscall.UTF16ToString(buf[:lido])
}

func nomeProcessoJanela(hwnd uintptr) string {
	var pid uint32
	_, _, _ = procGetWindowThreadProcessI.Call(hwnd, uintptr(unsafe.Pointer(&pid)))
	if pid == 0 {
		return ""
	}
	h, _, _ := procOpenProcess.Call(processQueryLimitedInfo, 0, uintptr(pid))
	if h == 0 {
		return ""
	}
	defer procCloseHandle.Call(h)

	buf := make([]uint16, 512)
	tam := uint32(len(buf))
	ok, _, _ := procQueryFullProcessImageName.Call(
		h, 0, uintptr(unsafe.Pointer(&buf[0])), uintptr(unsafe.Pointer(&tam)),
	)
	if ok == 0 || tam == 0 {
		return ""
	}
	caminho := syscall.UTF16ToString(buf[:tam])
	base := filepath.Base(caminho)
	return strings.TrimSuffix(base, filepath.Ext(base))
}

func janelaDeHWND(hwnd, fg uintptr) (Janela, bool) {
	if hwnd == 0 {
		return Janela{}, false
	}
	vis, _, _ := procIsWindowVisible.Call(hwnd)
	if vis == 0 {
		return Janela{}, false
	}
	titulo := strings.TrimSpace(tituloJanela(hwnd))
	if titulo == "" {
		return Janela{}, false
	}
	var rc winRect
	_, _, _ = procGetWindowRect.Call(hwnd, uintptr(unsafe.Pointer(&rc)))
	w := int(rc.Right - rc.Left)
	h := int(rc.Bottom - rc.Top)
	if w <= 0 || h <= 0 {
		return Janela{}, false
	}
	return Janela{
		ID:      fmt.Sprintf("0x%x", hwnd),
		App:     nomeProcessoJanela(hwnd),
		Titulo:  titulo,
		X:       int(rc.Left),
		Y:       int(rc.Top),
		Largura: w,
		Altura:  h,
		Ativa:   hwnd == fg,
	}, true
}

func (d *driverWindows) ListarJanelas() ([]Janela, error) {
	fg, _, _ := procGetForegroundWindow.Call()
	var lista []Janela
	cb := syscall.NewCallback(func(hwnd uintptr, _ uintptr) uintptr {
		if j, ok := janelaDeHWND(hwnd, fg); ok {
			lista = append(lista, j)
		}
		return 1 // continuar enumeração
	})
	_, _, _ = procEnumWindows.Call(cb, 0)
	return lista, nil
}

func (d *driverWindows) JanelaAtiva() (*Janela, error) {
	fg, _, _ := procGetForegroundWindow.Call()
	if fg == 0 {
		return nil, nil
	}
	j, ok := janelaDeHWND(fg, fg)
	if !ok {
		titulo := strings.TrimSpace(tituloJanela(fg))
		if titulo == "" {
			return nil, nil
		}
		j = Janela{
			ID:     fmt.Sprintf("0x%x", fg),
			App:    nomeProcessoJanela(fg),
			Titulo: titulo,
			Ativa:  true,
		}
	}
	return &j, nil
}

func (d *driverWindows) FocarJanela(alvo string) (*Janela, error) {
	fg, _, _ := procGetForegroundWindow.Call()
	termo := strings.ToLower(strings.TrimSpace(alvo))
	var alvoHWND uintptr
	var escolhida *Janela

	cb := syscall.NewCallback(func(hwnd uintptr, _ uintptr) uintptr {
		j, ok := janelaDeHWND(hwnd, fg)
		if !ok {
			return 1
		}
		if strings.ToLower(j.ID) == termo ||
			strings.Contains(strings.ToLower(j.App), termo) ||
			strings.Contains(strings.ToLower(j.Titulo), termo) {
			alvoHWND = hwnd
			copia := j
			escolhida = &copia
			return 0
		}
		return 1
	})
	_, _, _ = procEnumWindows.Call(cb, 0)
	if alvoHWND == 0 || escolhida == nil {
		return nil, fmt.Errorf("janela %q não encontrada", alvo)
	}
	min, _, _ := procIsIconic.Call(alvoHWND)
	if min != 0 {
		_, _, _ = procShowWindow.Call(alvoHWND, swRestore)
	}
	_, _, _ = procSetForegroundWindow.Call(alvoHWND)
	escolhida.Ativa = true
	return escolhida, nil
}

func (d *driverWindows) CapturarTelaBytes(qualidade int) ([]byte, error) {
	w, h := d.dimensoesTela()
	if w <= 0 || h <= 0 {
		return nil, errors.New("dimensões da tela indisponíveis no Windows")
	}
	hdcTela, _, _ := procGetDC.Call(0)
	if hdcTela == 0 {
		return nil, errors.New("GetDC falhou")
	}
	defer procReleaseDC.Call(0, hdcTela)

	hdcMem, _, _ := procCreateCompatibleDC.Call(hdcTela)
	if hdcMem == 0 {
		return nil, errors.New("CreateCompatibleDC falhou")
	}
	defer procDeleteDC.Call(hdcMem)

	hbmp, _, _ := procCreateCompatibleBitmap.Call(hdcTela, uintptr(w), uintptr(h))
	if hbmp == 0 {
		return nil, errors.New("CreateCompatibleBitmap falhou")
	}
	defer procDeleteObject.Call(hbmp)

	antigo, _, _ := procSelectObject.Call(hdcMem, hbmp)
	defer procSelectObject.Call(hdcMem, antigo)

	ok, _, err := procBitBlt.Call(hdcMem, 0, 0, uintptr(w), uintptr(h), hdcTela, 0, 0, srcCopy)
	if ok == 0 {
		return nil, fmt.Errorf("BitBlt falhou: %w", err)
	}

	bi := bitmapInfoHeader{
		BiSize:        uint32(unsafe.Sizeof(bitmapInfoHeader{})),
		BiWidth:       int32(w),
		BiHeight:      -int32(h), // negativo = top-down (linha 0 no topo)
		BiPlanes:      1,
		BiBitCount:    32,
		BiCompression: biRGB,
	}
	buf := make([]byte, w*h*4)
	linhas, _, err := procGetDIBits.Call(
		hdcMem, hbmp, 0, uintptr(h),
		uintptr(unsafe.Pointer(&buf[0])),
		uintptr(unsafe.Pointer(&bi)),
		dibRGBColors,
	)
	if linhas == 0 {
		return nil, fmt.Errorf("GetDIBits falhou: %w", err)
	}
	img := bgraParaRGBA(buf, w, h)
	return codificarJPEG(img, qualidade)
}

func (d *driverWindows) PosicaoCursor() (int, int, bool) {
	var pt winPoint
	ok, _, _ := procGetCursorPos.Call(uintptr(unsafe.Pointer(&pt)))
	if ok == 0 {
		return 0, 0, false
	}
	return int(pt.X), int(pt.Y), true
}

func (d *driverWindows) Mover(x, y int) error {
	ok, _, err := procSetCursorPos.Call(uintptr(int32(x)), uintptr(int32(y)))
	if ok == 0 {
		return fmt.Errorf("SetCursorPos: %w", err)
	}
	return nil
}

func enviarMouse(flags, dados uint32) error {
	in := winMouseInput{
		Type:      inputMouse,
		MouseData: dados,
		DwFlags:   flags,
	}
	n, _, err := procSendInput.Call(1, uintptr(unsafe.Pointer(&in)), unsafe.Sizeof(in))
	if n == 0 {
		return fmt.Errorf("SendInput mouse: %w", err)
	}
	return nil
}

func flagsBotaoWin(botao string) (uint32, uint32) {
	switch strings.ToLower(strings.TrimSpace(botao)) {
	case "direito", "right":
		return mouseEventRightDown, mouseEventRightUp
	case "meio", "middle":
		return mouseEventMiddleDown, mouseEventMiddleUp
	default:
		return mouseEventLeftDown, mouseEventLeftUp
	}
}

func (d *driverWindows) Clicar(x, y int, botao string, duplo bool) error {
	if err := d.Mover(x, y); err != nil {
		return err
	}
	down, up := flagsBotaoWin(botao)
	vezes := 1
	if duplo {
		vezes = 2
	}
	for i := 0; i < vezes; i++ {
		if err := enviarMouse(down, 0); err != nil {
			return err
		}
		if err := enviarMouse(up, 0); err != nil {
			return err
		}
		if duplo && i == 0 {
			time.Sleep(55 * time.Millisecond)
		}
	}
	return nil
}

func (d *driverWindows) Arrastar(ox, oy, dx, dy int, botao string) error {
	if err := d.Mover(ox, oy); err != nil {
		return err
	}
	down, up := flagsBotaoWin(botao)
	if err := enviarMouse(down, 0); err != nil {
		return err
	}
	defer func() { _ = enviarMouse(up, 0) }()
	time.Sleep(45 * time.Millisecond)
	passos := 6
	for i := 1; i <= passos; i++ {
		px := ox + (dx-ox)*i/passos
		py := oy + (dy-oy)*i/passos
		if err := d.Mover(px, py); err != nil {
			return err
		}
		time.Sleep(18 * time.Millisecond)
	}
	return nil
}

func (d *driverWindows) Rolar(dx, dy int, x, y *int) error {
	if x != nil && y != nil {
		if err := d.Mover(*x, *y); err != nil {
			return err
		}
	}
	if dy != 0 {
		if err := enviarMouse(mouseEventWheel, uint32(int32(dy*120))); err != nil {
			return err
		}
	}
	if dx != 0 {
		if err := enviarMouse(mouseEventHWheel, uint32(int32(dx*120))); err != nil {
			return err
		}
	}
	return nil
}

func enviarTecla(vk, scan uint16, flags uint32) error {
	in := winKeybdInput{
		Type:    inputKeyboard,
		WVk:     vk,
		WScan:   scan,
		DwFlags: flags,
	}
	n, _, err := procSendInput.Call(1, uintptr(unsafe.Pointer(&in)), unsafe.Sizeof(in))
	if n == 0 {
		return fmt.Errorf("SendInput teclado: %w", err)
	}
	return nil
}

func (d *driverWindows) Digitar(texto string) error {
	if texto == "" {
		return nil
	}
	unidades := utf16.Encode([]rune(texto))
	entradas := make([]winKeybdInput, 0, len(unidades)*2)
	for _, u := range unidades {
		entradas = append(entradas,
			winKeybdInput{Type: inputKeyboard, WScan: u, DwFlags: keyEventUnicode},
			winKeybdInput{Type: inputKeyboard, WScan: u, DwFlags: keyEventUnicode | keyEventKeyUp},
		)
	}
	n, _, err := procSendInput.Call(
		uintptr(len(entradas)),
		uintptr(unsafe.Pointer(&entradas[0])),
		unsafe.Sizeof(entradas[0]),
	)
	if int(n) != len(entradas) {
		return fmt.Errorf("SendInput digitar: %w", err)
	}
	return nil
}

func (d *driverWindows) Tecla(nome string) error {
	vk, ok := vkWindows(nome)
	if !ok {
		return fmt.Errorf("tecla %q não mapeada no Windows", nome)
	}
	if err := enviarTecla(vk, 0, 0); err != nil {
		return err
	}
	return enviarTecla(vk, 0, keyEventKeyUp)
}

func (d *driverWindows) Atalho(teclas []string) error {
	if len(teclas) == 0 {
		return errors.New("atalho vazio")
	}
	mods := make([]uint16, 0, len(teclas)-1)
	for _, m := range teclas[:len(teclas)-1] {
		vk, ok := modWindows(m)
		if !ok {
			return fmt.Errorf("modificador %q desconhecido no Windows", m)
		}
		mods = append(mods, vk)
	}
	ultima, ok := vkWindows(teclas[len(teclas)-1])
	if !ok {
		return fmt.Errorf("tecla %q desconhecida no Windows", teclas[len(teclas)-1])
	}
	for _, vk := range mods {
		if err := enviarTecla(vk, 0, 0); err != nil {
			return err
		}
	}
	errTap := enviarTecla(ultima, 0, 0)
	if errTap == nil {
		errTap = enviarTecla(ultima, 0, keyEventKeyUp)
	}
	for i := len(mods) - 1; i >= 0; i-- {
		_ = enviarTecla(mods[i], 0, keyEventKeyUp)
	}
	return errTap
}

func (d *driverWindows) AbrirApp(nome string) error {
	nome = strings.TrimSpace(nome)
	if nome == "" {
		return errors.New("informe o aplicativo")
	}
	verb, err := syscall.UTF16PtrFromString("open")
	if err != nil {
		return err
	}
	file, err := syscall.UTF16PtrFromString(nome)
	if err != nil {
		return err
	}
	r, _, _ := procShellExecuteW.Call(
		0, uintptr(unsafe.Pointer(verb)), uintptr(unsafe.Pointer(file)), 0, 0, swShowNormal,
	)
	if r <= 32 {
		return fmt.Errorf("ShellExecuteW falhou ao abrir %q (código %d)", nome, r)
	}
	return nil
}

func (d *driverWindows) IrWorkspace(alvo string) error {
	switch strings.ToLower(strings.TrimSpace(alvo)) {
	case "esquerda", "anterior", "-1":
		return d.Atalho([]string{"ctrl", "win", "left"})
	case "direita", "proxima", "próxima", "+1":
		return d.Atalho([]string{"ctrl", "win", "right"})
	default:
		return errors.New("no Windows use esquerda/anterior (-1) ou direita/próxima (+1) para trocar de área de trabalho")
	}
}

func (d *driverWindows) Maximizar() error {
	fg, _, _ := procGetForegroundWindow.Call()
	if fg == 0 {
		return errors.New("nenhuma janela ativa")
	}
	_, _, _ = procShowWindow.Call(fg, swMaximize)
	return nil
}

func (d *driverWindows) Redimensionar(largura, altura int) error {
	fg, _, _ := procGetForegroundWindow.Call()
	if fg == 0 {
		return errors.New("nenhuma janela ativa")
	}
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
	_, _, _ = procShowWindow.Call(fg, swRestore)
	var rc winRect
	_, _, _ = procGetWindowRect.Call(fg, uintptr(unsafe.Pointer(&rc)))
	ok, _, err := procSetWindowPos.Call(
		fg, 0,
		uintptr(rc.Left), uintptr(rc.Top),
		uintptr(int32(largura)), uintptr(int32(altura)),
		swpNoZOrder|swpShowWindow,
	)
	if ok == 0 {
		return fmt.Errorf("SetWindowPos: %w", err)
	}
	return nil
}

func (d *driverWindows) LerClipboard() (string, error) {
	ok, _, err := procOpenClipboard.Call(0)
	if ok == 0 {
		return "", fmt.Errorf("OpenClipboard: %w", err)
	}
	defer procCloseClipboard.Call()

	h, _, _ := procGetClipboardData.Call(cfUnicodeText)
	if h == 0 {
		return "", nil
	}
	tamBytes, _, _ := procGlobalSize.Call(h)
	if tamBytes < 2 {
		return "", nil
	}
	ptr, _, _ := procGlobalLock.Call(h)
	if ptr == 0 {
		return "", errors.New("GlobalLock falhou")
	}
	defer procGlobalUnlock.Call(h)

	n := int(tamBytes / 2)
	if n > 1<<20 {
		n = 1 << 20
	}
	buf := make([]uint16, n)
	_, _, _ = procRtlMoveMemory.Call(uintptr(unsafe.Pointer(&buf[0])), ptr, uintptr(n*2))
	return syscall.UTF16ToString(buf), nil
}

func (d *driverWindows) EscreverClipboard(texto string) error {
	ok, _, err := procOpenClipboard.Call(0)
	if ok == 0 {
		return fmt.Errorf("OpenClipboard: %w", err)
	}
	defer procCloseClipboard.Call()

	_, _, _ = procEmptyClipboard.Call()
	u16, err := syscall.UTF16FromString(texto)
	if err != nil {
		return err
	}
	tamBytes := uintptr(len(u16) * 2)
	h, _, err := procGlobalAlloc.Call(gmemMoveable, tamBytes)
	if h == 0 {
		return fmt.Errorf("GlobalAlloc: %w", err)
	}
	ptr, _, _ := procGlobalLock.Call(h)
	if ptr == 0 {
		_, _, _ = procGlobalFree.Call(h)
		return errors.New("GlobalLock falhou")
	}
	_, _, _ = procRtlMoveMemory.Call(ptr, uintptr(unsafe.Pointer(&u16[0])), tamBytes)
	_, _, _ = procGlobalUnlock.Call(h)

	res, _, err := procSetClipboardData.Call(cfUnicodeText, h)
	if res == 0 {
		_, _, _ = procGlobalFree.Call(h)
		return fmt.Errorf("SetClipboardData: %w", err)
	}
	return nil
}
