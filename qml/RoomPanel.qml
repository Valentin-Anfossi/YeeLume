import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

Rectangle {
    id: roomPane
    property var app
    property var backendApi
    function tr(key) { return app ? app.tr(key) : key }
    Layout.fillWidth: true
    Layout.fillHeight: true
    color: "#171a21"
    radius: 10
    clip: true                      // le contenu ne dépasse jamais du cadre gris
    visible: !app.settingsMode && app.tab === "rooms" && app.roomIndex >= 0 && app.currentRoom() !== null

    property var room: app.currentRoom()

    ScrollView {
        id: roomScroll
        anchors.fill: parent
        anchors.margins: 18
        clip: true
        contentWidth: availableWidth

        ColumnLayout {
            width: roomScroll.availableWidth
            spacing: 16

            RowLayout {
                Layout.fillWidth: true
                Label { text: ((roomPane.room && roomPane.room.emoji) || "🚪") + " " + (roomPane.room ? roomPane.room.name : ""); font.pixelSize: 24; font.bold: true; color: "#f5f5f5"; elide: Text.ElideRight; Layout.fillWidth: true }
                Label { text: (roomPane.room ? roomPane.room.count : 0) + " " + tr("bulbs_unit"); color: "#8fa3bf" }
                Button { text: tr("edit"); onClicked: app.openRoomDialog(roomPane.room.name, roomPane.room.emoji, roomPane.room.bulbs) }
                Button {
                    id: roomDelBtn
                    text: tr("delete")
                    ToolTip.text: tr("del_room_tip")
                    ToolTip.visible: hovered
                    onClicked: roomDelDialog.open()
                    // même style que le bouton edit, mais en rouge
                    background: Rectangle { radius: 6; color: "#2a1a1e"; border.color: "#e06060"; border.width: 1 }
                    contentItem: Label { text: roomDelBtn.text; color: "#e06060"; horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter }
                }
            }

            RowLayout {
                Layout.fillWidth: true
                spacing: 10
                Button { text: tr("room_on"); onClicked: backendApi.roomSetPower(roomPane.room.name, true) }
                Button { text: tr("room_off"); onClicked: backendApi.roomSetPower(roomPane.room.name, false) }
            }

            RowLayout {
                Layout.fillWidth: true
                spacing: 24

                ColorWheel {
                    id: roomWheel
                    Layout.preferredWidth: Math.min(230, roomPane.width * 0.4 - 36)
                    Layout.preferredHeight: Layout.preferredWidth
                    Layout.alignment: Qt.AlignVCenter
                    centerColor: app.roomWheelColor
                    onColorPicked: (h, s) => {
                        app.pendingRoomHex = app.hsvToHex(h, s, 1.0)
                        app.roomWheelColor = app.pendingRoomHex
                        roomColorTimer.restart()
                    }
                    onReleased: { const r = app.currentRoom(); if (r) backendApi.roomSetColor(r.name, app.pendingRoomHex) }
                }

                ColumnLayout {
                    Layout.fillWidth: true
                    spacing: 18

                    ColumnLayout {
                        Layout.fillWidth: true
                        spacing: 4
                        RowLayout {
                            Layout.fillWidth: true
                            Label { text: tr("brightness_room"); color: "#c8cfdb" }
                            Item { Layout.fillWidth: true }
                            Label { text: Math.round(roomBrightSlider.value) + " %"; color: "#8fa3bf" }
                        }
                        Slider {
                            id: roomBrightSlider
                            Layout.fillWidth: true
                            from: 1; to: 100; value: 100
                            onMoved: roomBrightTimer.restart()
                            onPressedChanged: if (!pressed && roomPane.room) backendApi.roomSetBrightness(roomPane.room.name, Math.round(value))
                        }
                    }

                    ColumnLayout {
                        Layout.fillWidth: true
                        spacing: 4
                        RowLayout {
                            Layout.fillWidth: true
                            Label { text: tr("temp_room"); color: "#c8cfdb" }
                            Item { Layout.fillWidth: true }
                            Label { text: Math.round(roomCtSlider.value) + " K"; color: "#8fa3bf" }
                        }
                        Slider {
                            id: roomCtSlider
                            Layout.fillWidth: true
                            from: 1700; to: 6500; stepSize: 50; value: 4000
                            onMoved: roomCtTimer.restart()
                            onPressedChanged: if (!pressed && roomPane.room) backendApi.roomSetCt(roomPane.room.name, Math.round(value))
                        }
                    }

                    ColumnLayout {
                        Layout.fillWidth: true
                        spacing: 6
                        Label { text: tr("quick_colors"); color: "#c8cfdb" }
                        Flow {
                            Layout.fillWidth: true
                            spacing: 8
                            // cercle + : ajoute la couleur actuellement sélectionnée
                            Rectangle {
                                width: 34; height: 34; radius: 17
                                color: "transparent"
                                border.color: "#8fa3bf"; border.width: 2
                                Label { anchors.centerIn: parent; text: "+"; color: "#8fa3bf"; font.pixelSize: 18; font.bold: true }
                                MouseArea { anchors.fill: parent; onClicked: backendApi.addQuickColor(app.roomWheelColor || "#FFFFFF") }
                            }
                            Repeater {
                                model: app.quickColors
                                delegate: Rectangle {
                                    required property string modelData
                                    width: 34; height: 34; radius: 17
                                    color: modelData
                                    border.color: "#00000088"
                                    MouseArea {
                                        anchors.fill: parent
                                        onClicked: {
                                            if (roomPane.room) {
                                                backendApi.roomSetColor(roomPane.room.name, modelData)
                                                app.pendingRoomHex = modelData
                                                app.roomWheelColor = modelData
                                            }
                                        }
                                    }
                                }
                            }
                            // cercle ✕ rouge : supprime la dernière quick color (dès la 1ʳᵉ)
                            Rectangle {
                                width: 34; height: 34; radius: 17
                                visible: app.quickColors.length > 0
                                color: "#e06060"
                                Label { anchors.centerIn: parent; text: "✕"; color: "#ffffff"; font.pixelSize: 15; font.bold: true }
                                MouseArea { anchors.fill: parent; onClicked: backendApi.removeLastQuickColor() }
                            }
                        }
                    }
                }
            }

            Label {
                Layout.fillWidth: true
                wrapMode: Text.WordWrap
                color: "#8fa3bf"; font.pixelSize: 12
                // noms des lampes (pas les IPs)
                text: roomPane.room ? roomPane.room.bulbs.map(function(h) {
                    const r = backendApi.rowOfHost(h)
                    return r >= 0 ? backendApi.bulbInfo(r).name : h
                }).join(", ") : ""
            }
        }
    }
    Timer { id: roomBrightTimer; interval: 150; onTriggered: { const r = app.currentRoom(); if (r) backendApi.roomSetBrightness(r.name, Math.round(roomBrightSlider.value)) } }
    Timer { id: roomCtTimer; interval: 150; onTriggered: { const r = app.currentRoom(); if (r) backendApi.roomSetCt(r.name, Math.round(roomCtSlider.value)) } }
    Timer { id: roomColorTimer; interval: 120; onTriggered: { const r = app.currentRoom(); if (r) backendApi.roomSetColor(r.name, app.pendingRoomHex) } }
}
