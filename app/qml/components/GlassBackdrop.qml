import QtQuick
import QtQuick.Shapes

// The colour field the glass theme's panes sit on. Translucent panes over a flat
// colour read as grey boxes; over soft light they read as glass.
// Colours here are Qt order, #AARRGGBB.
Item {
    id: root

    component Glow: Shape {
        id: glow
        property color tint
        property real cx
        property real cy
        property real r
        anchors.fill: parent
        preferredRendererType: Shape.CurveRenderer
        ShapePath {
            strokeWidth: -1
            fillGradient: RadialGradient {
                centerX: glow.cx; centerY: glow.cy
                centerRadius: glow.r
                focalX: glow.cx; focalY: glow.cy
                GradientStop { position: 0.0; color: glow.tint }
                GradientStop { position: 1.0; color: "#00000000" }
            }
            startX: 0; startY: 0
            PathLine { x: root.width; y: 0 }
            PathLine { x: root.width; y: root.height }
            PathLine { x: 0; y: root.height }
            PathLine { x: 0; y: 0 }
        }
    }

    Rectangle {
        anchors.fill: parent
        gradient: Gradient {
            GradientStop { position: 0.0; color: "#ff141a2e" }
            GradientStop { position: 1.0; color: "#ff0a0d16" }
        }
    }

    Glow { tint: "#b04f7cff"; cx: root.width * 0.12; cy: root.height * 0.05; r: root.width * 0.48 }
    Glow { tint: "#a0b45cff"; cx: root.width * 0.92; cy: root.height * 0.10; r: root.width * 0.42 }
    Glow { tint: "#882ee6ff"; cx: root.width * 0.50; cy: root.height * 1.05; r: root.width * 0.55 }
    Glow { tint: "#40ff6ec7"; cx: root.width * 0.80; cy: root.height * 0.60; r: root.width * 0.28 }
}
