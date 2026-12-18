import QtQuick

// Roue de couleur HSV (teinte = angle, saturation = rayon).
// Le disque est une Image pré-rendue en PNG par le backend (wheelImage) :
// AUCUN Canvas, AUCUN repaint → aucun risque de bloquer le thread principal.
// La pastille centrale est un Rectangle séparé.
Item {
    id: wheel
    signal colorPicked(real h, real s)   // h 0..360, s 0..1
    signal released()
    property color centerColor: "#ffffff"

    Image {
        anchors.fill: parent
        source: wheelImage
        fillMode: Image.PreserveAspectFit
        smooth: true
    }

    // pastille centrale = couleur actuelle
    Rectangle {
        anchors.centerIn: parent
        width: Math.min(parent.width, parent.height) * 0.52
        height: width
        radius: width / 2
        color: wheel.centerColor
        border.color: "#00000088"
        border.width: 2
    }

    MouseArea {
        anchors.fill: parent
        onPressed: (mouse) => pick(mouse)
        onPositionChanged: (mouse) => { if (pressed) pick(mouse) }
        onReleased: wheel.released()
        function pick(mouse) {
            const cx = wheel.width / 2, cy = wheel.height / 2
            const dx = mouse.x - cx, dy = mouse.y - cy
            const d = Math.sqrt(dx * dx + dy * dy)
            const R = Math.min(wheel.width, wheel.height) / 2
            const hole = R * 0.26
            if (d > hole && d <= R) {
                let h = Math.atan2(dy, dx) * 180 / Math.PI
                if (h < 0) h += 360
                wheel.colorPicked(h, Math.min(1, (d - hole) / (R - hole)))
            }
        }
    }
}
