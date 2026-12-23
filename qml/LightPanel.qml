import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

Rectangle {
    id: bulbPane
    property var app
    property var backendApi
    property var wheelControl: wheel
    property var powerControl: powerSwitch
    property var brightnessControl: brightSlider
    property var ctControl: ctSlider
    property var delaySwitchControl: delaySwitch
    property var delaySliderControl: delaySlider
    property var colorTimerControl: colorTimer
    function tr(key) { return app ? app.tr(key) : key }
    Layout.fillWidth: true
    Layout.fillHeight: true
    color: "#171a21"
    radius: 10
    visible: !app.settingsMode && app.tab === "bulbs" && app.onlineCount > 0 && app.info.online === true

    ColumnLayout {
        anchors.fill: parent
        anchors.margins: 18
        spacing: 14

        RowLayout {
            Layout.fillWidth: true
            ColumnLayout {
                spacing: 2
                Layout.fillWidth: true
                RowLayout {
                    Layout.fillWidth: true
                    spacing: 4
                    Item {
                        id: nameArea
                        height: 30
                        Layout.preferredWidth: Math.min(nameArea.parent.width - 50, Math.max(120, nameLblCard.implicitWidth))
                        Layout.maximumWidth: nameArea.parent.width - 50
                        clip: true
                        Label {
                            id: nameLblCard
                            visible: !app.editingName
                            anchors.left: parent.left
                            anchors.verticalCenter: parent.verticalCenter
                            width: Math.min(implicitWidth, parent.width)
                            text: app.info.name || "—"
                            font.pixelSize: 24; font.bold: true; color: "#f5f5f5"
                            elide: Text.ElideRight
                        }
                        TextField {
                            id: cardNameEditor
                            visible: app.editingName
                            anchors.fill: parent
                            font.pixelSize: 18
                            onAccepted: {
                                if (text.trim()) backendApi.renameBulb(app.current, text.trim())
                                app.editingName = false
                            }
                            Keys.onEscapePressed: app.editingName = false
                            onActiveFocusChanged: if (!activeFocus) app.editingName = false
                        }
                    }
                    Button {
                        text: "✏️"
                        flat: true
                        Layout.preferredWidth: 32
                        Layout.preferredHeight: 28
                        ToolTip.text: tr("rename")
                        ToolTip.visible: hovered
                        onClicked: {
                            cardNameEditor.text = app.info.name || ""
                            app.editingName = true
                            cardNameEditor.forceActiveFocus()
                            cardNameEditor.selectAll()
                        }
                    }
                    Item { Layout.fillWidth: true }
                }
                Label { text: (app.info.host || "") + " · " + tr("model") + " " + (app.info.model || "?"); color: "#8fa3bf"; font.pixelSize: 12 }
            }
            Label { text: app.info.power ? tr("on") : tr("off"); color: app.info.power ? "#7ee2a8" : "#8fa3bf"; font.bold: true }
            Switch {
                id: powerSwitch
                objectName: "lightPowerSwitch"
                // Anti-reclick ciblé : les autres contrôles restent actifs.
                enabled: !app.info.pending
                onToggled: if (!app._syncing) app.sendLightStateWithPower(true)
            }
        }

        // Sélecteur de mode : la température est le mode par défaut.
        RowLayout {
            objectName: "lightModeToggle"
            Layout.fillWidth: true
            spacing: 8
            Label { text: tr("color_mode"); color: "#8fa3bf"; font.pixelSize: 12 }
            Button {
                text: tr("temp")
                highlighted: app.lightMode === "ct"
                onClicked: app.setLightMode("ct")
            }
            Button {
                text: tr("scene_color")
                highlighted: app.lightMode === "rgb"
                onClicked: app.setLightMode("rgb")
            }
            Item { Layout.fillWidth: true }
        }

        RowLayout {
            Layout.fillWidth: true
            Layout.fillHeight: true
            spacing: 24

            ColorWheel {
                id: wheel
                objectName: "lightColorWheel"
                visible: app.lightMode === "rgb"
                Layout.preferredWidth: Math.min(230, bulbPane.width * 0.4)
                Layout.preferredHeight: Layout.preferredWidth
                Layout.alignment: Qt.AlignVCenter
                onColorPicked: (h, s) => {
                    app._colorEditing = true
                    app.pendingHex = app.hsvToHex(h, s, 1.0)
                    app.lightRgbHex = app.pendingHex
                    wheel.centerColor = app.pendingHex
                    colorTimer.restart()
                }
                onReleased: {
                    app._colorEditing = false
                    app.sendLightState()
                }
            }

            ColumnLayout {
                Layout.fillWidth: true
                spacing: 18

                ColumnLayout {
                    Layout.fillWidth: true
                    spacing: 4
                    RowLayout {
                        Layout.fillWidth: true
                        Label { text: tr("brightness"); color: "#c8cfdb" }
                        Item { Layout.fillWidth: true }
                        Label { text: Math.round(brightSlider.value) + " %"; color: "#8fa3bf" }
                    }
                    Slider {
                        id: brightSlider
                        objectName: "lightBrightnessSlider"
                        Layout.fillWidth: true
                        from: 1; to: 100; stepSize: 1
                        onMoved: brightTimer.restart()
                        onPressedChanged: if (!pressed) app.sendLightState()
                    }
                }

                ColumnLayout {
                    objectName: "lightCtControls"
                    Layout.fillWidth: true
                    visible: app.lightMode === "ct"
                    spacing: 4
                    // visible aussi pour les strips : le backend émule le CT en RGB
                    RowLayout {
                        Layout.fillWidth: true
                        Label {
                            text: tr("temp") + (String(app.info.model || "").startsWith("strip") ? " " + tr("temp_emulated") : "")
                            color: "#c8cfdb"
                        }
                        Item { Layout.fillWidth: true }
                        Label { text: Math.round(ctSlider.value) + " K"; color: "#8fa3bf" }
                    }
                    Slider {
                        id: ctSlider
                        objectName: "lightCtSlider"
                        Layout.fillWidth: true
                        from: 1700; to: 6500; stepSize: 50
                        onMoved: ctTimer.restart()
                        onPressedChanged: if (!pressed) app.sendLightState()
                    }
                }

                // color flow (uniquement si la lampe le supporte)
                Button {
                    Layout.fillWidth: true
                    visible: app.info.supportsFlow === true
                    text: tr("flow_btn")
                    highlighted: app.info.flowing === 1
                    onClicked: backendApi.setFlow(app.current, app.info.flowing !== 1)
                }

                // extinction auto avec timer (set_delayoff)
                RowLayout {
                    Layout.fillWidth: true
                    visible: app.info.supportsDelayoff === true
                    spacing: 10
                    Switch {
                        id: delaySwitch
                        onToggled: if (!app._syncing) backendApi.setDelayoff(app.current, checked ? Math.round(delaySlider.value) : 0)
                    }
                    Label { text: tr("auto_off"); color: "#c8cfdb" }
                    Slider {
                        id: delaySlider
                        Layout.fillWidth: true
                        from: 5; to: 240; stepSize: 5; value: 30
                        enabled: delaySwitch.checked
                        onPressedChanged: if (!pressed && delaySwitch.checked) backendApi.setDelayoff(app.current, Math.round(value))
                    }
                    Label { text: Math.round(delaySlider.value) + " " + tr("minutes"); color: "#8fa3bf" }
                }

                Item { Layout.fillHeight: true }

                Item { Layout.fillHeight: true }
            }
        }
    }

    // Envois throttlés pendant les drags : chaque envoi contient tout l'état
    // affiché (power, brightness et le mode CT/RGB sélectionné).
    Timer { id: colorTimer; interval: 120; onTriggered: app.sendLightState() }
    Timer { id: brightTimer; interval: 150; onTriggered: app.sendLightState() }
    Timer { id: ctTimer; interval: 150; onTriggered: app.sendLightState() }
}
