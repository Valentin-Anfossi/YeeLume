import QtQuick

Item {
    id: root

    property int titleHeight: 40

    implicitWidth: titleRow.implicitWidth
    implicitHeight: titleRow.implicitHeight

    Row {
        id: titleRow
        spacing: 8

        Image {
            id: iconImage
            width: root.titleHeight
            height: root.titleHeight
            source: "../assets/icon_small.png"
            fillMode: Image.PreserveAspectFit
            smooth: true
        }

        Image {
            id: textImage
            width: sourceSize.height > 0 ? root.titleHeight * sourceSize.width / sourceSize.height : 0
            height: root.titleHeight
            source: "../assets/text_light_small.png"
            fillMode: Image.PreserveAspectFit
            smooth: true
        }
    }
}
