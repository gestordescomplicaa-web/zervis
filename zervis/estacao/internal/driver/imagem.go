package driver

import (
	"bytes"
	"fmt"
	"image"
	"image/jpeg"
	_ "image/png" // habilita decodificação PNG de capturas (spectacle/gnome-screenshot/portal)
)

func qualidadeSegura(q int) int {
	if q < 30 || q > 95 {
		return 75
	}
	return q
}

// bgraParaRGBA converte um buffer 32-bit BGRA top-down (GetDIBits no Windows) para image.RGBA.
func bgraParaRGBA(buf []byte, w, h int) *image.RGBA {
	img := image.NewRGBA(image.Rect(0, 0, w, h))
	total := w * h * 4
	if len(buf) < total {
		total = len(buf) - (len(buf) % 4)
	}
	pix := img.Pix
	for i := 0; i < total; i += 4 {
		pix[i+0] = buf[i+2] // R
		pix[i+1] = buf[i+1] // G
		pix[i+2] = buf[i+0] // B
		pix[i+3] = 255      // A opaco
	}
	return img
}

// redimensionarBilinear reescala uma imagem em Go puro (ex.: macOS Retina 2x -> pontos lógicos 1x).
func redimensionarBilinear(src image.Image, dstW, dstH int) *image.RGBA {
	bounds := src.Bounds()
	srcW := bounds.Dx()
	srcH := bounds.Dy()
	if srcW <= 0 || srcH <= 0 || dstW <= 0 || dstH <= 0 {
		return image.NewRGBA(image.Rect(0, 0, 1, 1))
	}
	dst := image.NewRGBA(image.Rect(0, 0, dstW, dstH))
	xRatio := float64(srcW) / float64(dstW)
	yRatio := float64(srcH) / float64(dstH)

	for y := 0; y < dstH; y++ {
		fy := (float64(y)+0.5)*yRatio - 0.5
		if fy < 0 {
			fy = 0
		}
		y0 := int(fy)
		y1 := y0 + 1
		if y1 >= srcH {
			y1 = srcH - 1
		}
		wy := fy - float64(y0)

		for x := 0; x < dstW; x++ {
			fx := (float64(x)+0.5)*xRatio - 0.5
			if fx < 0 {
				fx = 0
			}
			x0 := int(fx)
			x1 := x0 + 1
			if x1 >= srcW {
				x1 = srcW - 1
			}
			wx := fx - float64(x0)

			r00, g00, b00, _ := src.At(bounds.Min.X+x0, bounds.Min.Y+y0).RGBA()
			r10, g10, b10, _ := src.At(bounds.Min.X+x1, bounds.Min.Y+y0).RGBA()
			r01, g01, b01, _ := src.At(bounds.Min.X+x0, bounds.Min.Y+y1).RGBA()
			r11, g11, b11, _ := src.At(bounds.Min.X+x1, bounds.Min.Y+y1).RGBA()

			interp := func(c00, c10, c01, c11 uint32) uint8 {
				top := float64(c00)*(1-wx) + float64(c10)*wx
				bot := float64(c01)*(1-wx) + float64(c11)*wx
				v := int((top*(1-wy) + bot*wy) / 257.0)
				if v < 0 {
					return 0
				}
				if v > 255 {
					return 255
				}
				return uint8(v)
			}

			off := dst.PixOffset(x, y)
			dst.Pix[off+0] = interp(r00, r10, r01, r11)
			dst.Pix[off+1] = interp(g00, g10, g01, g11)
			dst.Pix[off+2] = interp(b00, b10, b01, b11)
			dst.Pix[off+3] = 255
		}
	}
	return dst
}

func codificarJPEG(img image.Image, qualidade int) ([]byte, error) {
	var buf bytes.Buffer
	if err := jpeg.Encode(&buf, img, &jpeg.Options{Quality: qualidadeSegura(qualidade)}); err != nil {
		return nil, fmt.Errorf("codificar jpeg: %w", err)
	}
	return buf.Bytes(), nil
}

// converterParaJPEG decodifica PNG/JPEG, reescala quando a captura vem em HiDPI/Retina 2x
// (alvoW/alvoH > 0 e captura maior que o espaço lógico) e devolve JPEG na qualidade pedida.
func converterParaJPEG(raw []byte, alvoW, alvoH, qualidade int) ([]byte, error) {
	img, _, err := image.Decode(bytes.NewReader(raw))
	if err != nil {
		return nil, fmt.Errorf("decodificar captura: %w", err)
	}
	b := img.Bounds()
	if alvoW > 0 && alvoH > 0 && (b.Dx() > alvoW || b.Dy() > alvoH) {
		img = redimensionarBilinear(img, alvoW, alvoH)
	}
	return codificarJPEG(img, qualidade)
}
