import CoreGraphics
import SwiftUI
import SaturnCore
import SaturnDesign

// Hito M4 (§5 y §7): superposición de recuadros faciales sobre foto o fotograma de vídeo.
//
// Reglas inquebrantables (§5 / §7 M4):
//  - Oculta por defecto (`state.effectiveShowBoxes == false`).
//  - Cero emojis: solo SF Symbols y tipografía limpia con contraste WCAG AA (`accInk` sobre `acc1`).
//  - Soporta enfoque temporal (al pulsar un minuto del vídeo) y modo de dibujo manual
//    de caja facial por arrastre, convirtiendo a coordenadas reales en píxeles `[x1,y1,x2,y2]`.

struct FaceOverlayView: View {
    let faces: [ViewerFaceBox]
    let mediaKind: ViewerMediaKind
    let currentTimeMs: Int
    let imageSize: CGSize
    let displayRect: CGRect
    let palette: ThemePalette
    @Binding var state: FaceOverlayState
    var onSelectBox: ((ViewerFaceBox) -> Void)?
    var onCreateManualBox: ((Double, Double, Double, Double) -> Void)?

    @State private var dragStart: CGPoint?
    @State private var dragCurrent: CGPoint?

    private var activeBoxes: [ViewerFaceBox] {
        state.visibleFaces(from: faces, kind: mediaKind, currentTimeMs: currentTimeMs)
    }

    private var draftRect: CGRect? {
        guard let start = dragStart, let current = dragCurrent else { return nil }
        return CGRect(
            x: min(start.x, current.x),
            y: min(start.y, current.y),
            width: abs(current.x - start.x),
            height: abs(current.y - start.y))
            .intersection(displayRect)
    }

    var body: some View {
        ZStack(alignment: .topLeading) {
            if state.effectiveShowBoxes {
                ForEach(activeBoxes) { box in
                    faceBoxOverlay(box)
                }
            }

            if state.isDrawingManualBox {
                // Superficie de captura de arrastre únicamente sobre el rectángulo visible del medio.
                Color.clear
                    .contentShape(Rectangle())
                    .frame(width: max(0, displayRect.width), height: max(0, displayRect.height))
                    .offset(x: displayRect.minX, y: displayRect.minY)
                    .gesture(manualDrawGesture)

                if let rect = draftRect, !rect.isNull, rect.width > 1, rect.height > 1 {
                    RoundedRectangle(cornerRadius: 4)
                        .stroke(
                            palette.acc1.color,
                            style: StrokeStyle(lineWidth: 2, dash: [6, 4])
                        )
                        .background(
                            RoundedRectangle(cornerRadius: 4)
                                .fill(palette.acc1.color.opacity(0.16))
                        )
                        .frame(width: rect.width, height: rect.height)
                        .offset(x: rect.minX, y: rect.minY)
                        .allowsHitTesting(false)
                }

                manualDrawingHintBanner
            }
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .topLeading)
    }

    @ViewBuilder
    private func faceBoxOverlay(_ box: ViewerFaceBox) -> some View {
        let viewRect = ViewerGeometry.pixelRectToViewRect(
            box.pixelRect, imageSize: imageSize, displayRect: displayRect)
        let isFocused = state.temporaryFocusBoxID == box.id || state.selectedBoxID == box.id

        if viewRect.width >= 4 && viewRect.height >= 4 {
            ZStack(alignment: .topLeading) {
                RoundedRectangle(cornerRadius: 4)
                    .stroke(
                        isFocused ? palette.acc1.color : palette.acc2.color.opacity(0.9),
                        lineWidth: isFocused ? 2.5 : 1.75
                    )
                    .background(
                        RoundedRectangle(cornerRadius: 4)
                            .fill(isFocused ? palette.acc1.color.opacity(0.14) : Color.clear)
                    )
                    .frame(width: viewRect.width, height: viewRect.height)
                    .offset(x: viewRect.minX, y: viewRect.minY)
                    .contentShape(Rectangle())
                    .onTapGesture {
                        state.selectedBoxID = box.id
                        onSelectBox?(box)
                    }

                // Etiqueta con contraste WCAG AA (`accInk` sobre `acc1` / `acc2`, §5).
                HStack(spacing: 4) {
                    Image(systemName: box.isManual ? "viewfinder.circle.fill" : "person.crop.circle")
                        .font(.system(size: 10, weight: .semibold))
                    Text(box.displayLabel)
                        .font(.system(size: 10, weight: .semibold))
                        .lineLimit(1)
                }
                .foregroundStyle(palette.accInk.color)
                .padding(.horizontal, 6)
                .padding(.vertical, 2)
                .background(
                    Capsule().fill(isFocused ? palette.acc1.color : palette.acc2.color)
                )
                .offset(
                    x: viewRect.minX,
                    y: max(displayRect.minY + 2, viewRect.minY - 22)
                )
                .allowsHitTesting(false)
            }
        }
    }

    private var manualDrawingHintBanner: some View {
        HStack(spacing: 8) {
            Image(systemName: "plus.viewfinder")
                .font(.system(size: 12, weight: .semibold))
            Text("Arrastra sobre la imagen para marcar un rostro")
                .font(.system(size: 12, weight: .medium))
            Button("Cancelar") {
                dragStart = nil
                dragCurrent = nil
                state.setDrawingManualBox(false)
            }
            .buttonStyle(.plain)
            .font(.system(size: 11, weight: .semibold))
            .padding(.horizontal, 8)
            .padding(.vertical, 3)
            .background(Capsule().fill(palette.acc1.color))
            .foregroundStyle(palette.accInk.color)
        }
        .foregroundStyle(palette.tx.color)
        .padding(.horizontal, 12)
        .padding(.vertical, 7)
        .background(
            Capsule()
                .fill(palette.appBg.color.opacity(0.92))
                .overlay(Capsule().stroke(palette.acc1.color.opacity(0.6), lineWidth: 1))
        )
        .padding(.top, 12)
        .frame(maxWidth: .infinity, alignment: .top)
    }

    private var manualDrawGesture: some Gesture {
        DragGesture(minimumDistance: 4, coordinateSpace: .local)
            .onChanged { value in
                // Local respecto al overlay desplazado a `displayRect.origin`: sumamos origen.
                let origin = displayRect.origin
                let start = CGPoint(x: origin.x + value.startLocation.x, y: origin.y + value.startLocation.y)
                let current = CGPoint(x: origin.x + value.location.x, y: origin.y + value.location.y)
                dragStart = start
                dragCurrent = current
            }
            .onEnded { value in
                let origin = displayRect.origin
                let start = CGPoint(x: origin.x + value.startLocation.x, y: origin.y + value.startLocation.y)
                let current = CGPoint(x: origin.x + value.location.x, y: origin.y + value.location.y)
                let rawRect = CGRect(
                    x: min(start.x, current.x),
                    y: min(start.y, current.y),
                    width: abs(current.x - start.x),
                    height: abs(current.y - start.y))
                dragStart = nil
                dragCurrent = nil

                if let (x1, y1, x2, y2) = ViewerGeometry.viewRectToPixelBox(
                    rawRect, imageSize: imageSize, displayRect: displayRect
                ) {
                    onCreateManualBox?(x1, y1, x2, y2)
                    state.setDrawingManualBox(false)
                }
            }
    }
}
