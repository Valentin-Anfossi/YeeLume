import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

ApplicationWindow {
    id: root
    width: 940
    height: 600
    minimumWidth: 720      // évite que les contrôles sortent du cadre en fenêtre étroite
    minimumHeight: 470
    visible: true
    title: "Yeelight"
    color: "#12141a"

    property int current: 0
    property var info: ({})
    property string status: ""
    property string pendingHex: "#FFFFFF"
    property bool _syncing: false

    property string tab: "bulbs"          // "bulbs" | "rooms"
    property int roomIndex: -1
    property string editingRoom: ""       // "" = création
    property var dialogHosts: []
    property var rooms: []

    function hsvToHex(h, s, v) {
        const c = v * s
        const x = c * (1 - Math.abs(((h / 60) % 2) - 1))
        const m = v - c
        let r = 0, g = 0, b = 0
        if (h < 60) { r = c; g = x }
        else if (h < 120) { r = x; g = c }
        else if (h < 180) { g = c; b = x }
        else if (h < 240) { g = x; b = c }
        else if (h < 300) { r = x; b = c }
        else { r = c; b = x }
        const to2 = (n) => Math.round((n + m) * 255).toString(16).padStart(2, "0")
        return ("#" + to2(r) + to2(g) + to2(b)).toUpperCase()
    }

    function refreshInfo() {
        if (!backend || root.current < 0 || root.current >= backend.bulbsModel.rowCount()) return
        root._syncing = true
        root.info = backend.bulbInfo(root.current)
        list.currentIndex = root.current
        if (!brightSlider.pressed) brightSlider.value = root.info.bright
        if (!ctSlider.pressed) ctSlider.value = root.info.ct
        if (!powerSwitch.pressed) powerSwitch.checked = root.info.power
        wheel.centerColor = root.info.power ? root.info.hex : "#555566"
        root._syncing = false
    }

    function refreshRooms() { if (backend) root.rooms = backend.roomsList }

    function openRoomDialog(name, hosts) {
        root.editingRoom = name || ""
        roomNameField.text = name || ""
        root.dialogHosts = (hosts || []).slice()
        roomDialog.open()
    }

    function currentRoom() {
        if (root.roomIndex < 0 || root.roomIndex >= root.rooms.length) return null
        return root.rooms[root.roomIndex]
    }

    Connections {
        target: backend ? backend.bulbsModel : null
        function onDataChanged() { root.refreshInfo() }
        function onModelReset() {
            if (backend && root.current >= backend.bulbsModel.rowCount())
                root.current = backend.bulbsModel.rowCount() - 1
            root.refreshInfo()
        }
    }
    Connections {
        target: backend
        function onStatusMessage(m) { root.status = m }
        function onScanFinished() { root.refreshInfo() }
        function onRoomsChanged() { root.refreshRooms() }
    }

    // envois throttlés pendant les drags
    Timer { id: colorTimer; interval: 120; onTriggered: backend.setColor(root.current, root.pendingHex) }
    Timer { id: brightTimer; interval: 150; onTriggered: backend.setBrightness(root.current, Math.round(brightSlider.value)) }
    Timer { id: ctTimer; interval: 150; onTriggered: backend.setCt(root.current, Math.round(ctSlider.value)) }
    Timer { id: roomBrightTimer; interval: 150; onTriggered: { const r = root.currentRoom(); if (r) backend.roomSetBrightness(r.name, Math.round(roomBrightSlider.value)) } }

    header: Rectangle {
        height: 58
        color: "#1a1d24"
        RowLayout {
            anchors.fill: parent
            anchors.leftMargin: 14
            anchors.rightMargin: 14
            Label { text: "💡 Yeelight"; font.pixelSize: 20; font.bold: true; color: "#f0f0f0" }
            Label {
                text: root.status
                color: "#8fa3bf"
                font.pixelSize: 12
                Layout.fillWidth: true
                elide: Text.ElideRight
            }
            Button { text: "🔍 Rechercher"; onClicked: backend.discover() }
            Button { text: "Tout ON"; onClicked: backend.allOn() }
            Button { text: "Tout OFF"; onClicked: backend.allOff() }
        }
    }

    RowLayout {
        anchors.fill: parent
        anchors.margins: 12
        spacing: 14

        // ---------- sidebar ----------
        Rectangle {
            Layout.fillHeight: true
            Layout.preferredWidth: 250
            Layout.minimumWidth: 200
            color: "#171a21"
            radius: 10
            ColumnLayout {
                anchors.fill: parent
                anchors.margins: 6
                spacing: 6

                RowLayout {
                    Layout.fillWidth: true
                    Button {
                        text: "💡 Lampes"
                        Layout.fillWidth: true
                        highlighted: root.tab === "bulbs"
                        onClicked: root.tab = "bulbs"
                    }
                    Button {
                        text: "🚪 Rooms"
                        Layout.fillWidth: true
                        highlighted: root.tab === "rooms"
                        onClicked: { root.tab = "rooms"; root.refreshRooms() }
                    }
                }

                // ----- liste des lampes -----
                ListView {
                    id: list
                    Layout.fillWidth: true
                    Layout.fillHeight: true
                    visible: root.tab === "bulbs"
                    clip: true
                    model: backend ? backend.bulbsModel : null
                    currentIndex: root.current
                    delegate: Rectangle {
                        id: del
                        required property int index
                        required property string name
                        required property string host
                        required property bool online
                        required property bool power
                        required property int bright
                        required property string hex
                        width: list.width - 12
                        height: 66
                        radius: 8
                        opacity: online ? 1.0 : 0.45
                        color: list.currentIndex === index ? "#2b3a55" : (index % 2 ? "#1a1d24" : "#171a21")
                        RowLayout {
                            anchors.fill: parent
                            anchors.margins: 10
                            spacing: 10
                            Rectangle {
                                width: 16; height: 16; radius: 8
                                color: power ? hex : "#4a4f5a"
                                border.color: "#00000066"
                            }
                            ColumnLayout {
                                spacing: 2
                                Layout.fillWidth: true
                                Item {
                                    Layout.fillWidth: true
                                    height: 20
                                    Label {
                                        id: nameLbl
                                        visible: !nameEditor.visible
                                        anchors.fill: parent
                                        text: name
                                        color: "#eeeeee"; font.bold: true; elide: Text.ElideRight
                                        ToolTip.text: "Double-clic pour renommer"
                                        ToolTip.visible: nameMa.containsMouse
                                        MouseArea { id: nameMa; anchors.fill: parent; hoverEnabled: true
                                            onDoubleClicked: { nameEditor.text = name; nameEditor.visible = true; nameEditor.forceActiveFocus(); nameEditor.selectAll() } }
                                    }
                                    TextField {
                                        id: nameEditor
                                        visible: false
                                        anchors.fill: parent
                                        text: name
                                        onAccepted: { if (text.trim()) backend.renameBulb(del.index, text.trim()); visible = false }
                                        Keys.onEscapePressed: visible = false
                                        onActiveFocusChanged: if (!activeFocus) visible = false
                                    }
                                }
                                Label {
                                    text: host + " · " + (!online ? "hors ligne" : (power ? ("ON · " + bright + "%") : "OFF"))
                                    color: "#8fa3bf"; font.pixelSize: 11
                                }
                            }
                        }
                        MouseArea {
                            anchors.fill: parent
                            onClicked: { root.current = del.index; root.refreshInfo() }
                        }
                    }
                    Label {
                        visible: list.count === 0
                        anchors.centerIn: parent
                        text: "Aucune lampe\nClique sur 🔍 Rechercher"
                        horizontalAlignment: Text.AlignHCenter
                        color: "#8fa3bf"
                    }
                }

                // ----- liste des rooms -----
                ListView {
                    id: roomsList
                    Layout.fillWidth: true
                    Layout.fillHeight: true
                    visible: root.tab === "rooms"
                    clip: true
                    model: root.rooms
                    currentIndex: root.roomIndex
                    delegate: Rectangle {
                        id: rdel
                        required property int index
                        required property string name
                        required property int count
                        required property var bulbs
                        width: roomsList.width - 12
                        height: 46
                        radius: 8
                        color: roomsList.currentIndex === index ? "#2b3a55" : (index % 2 ? "#1a1d24" : "#171a21")
                        RowLayout {
                            anchors.fill: parent
                            anchors.margins: 8
                            spacing: 6
                            Label { text: "🚪 " + name + " (" + count + ")"; color: "#eeeeee"; elide: Text.ElideRight; Layout.fillWidth: true }
                            Button { text: "✎"; flat: true; onClicked: root.openRoomDialog(name, bulbs) }
                            Button { text: "🗑"; flat: true; onClicked: backend.deleteRoom(name) }
                        }
                        MouseArea { anchors.fill: parent; onClicked: root.roomIndex = rdel.index }
                    }
                    Label {
                        visible: roomsList.count === 0
                        anchors.centerIn: parent
                        text: "Aucune room\nCrée-en une avec ＋"
                        horizontalAlignment: Text.AlignHCenter
                        color: "#8fa3bf"
                    }
                }

                Button {
                    Layout.fillWidth: true
                    visible: root.tab === "rooms"
                    text: "＋ Nouvelle room"
                    onClicked: root.openRoomDialog("", [])
                }
            }
        }

        // ---------- panneau détail lampe ----------
        Rectangle {
            id: bulbPane
            Layout.fillWidth: true
            Layout.fillHeight: true
            color: "#171a21"
            radius: 10
            visible: root.tab === "bulbs" && list.count > 0

            ColumnLayout {
                anchors.fill: parent
                anchors.margins: 18
                spacing: 14

                RowLayout {
                    Layout.fillWidth: true
                    ColumnLayout {
                        spacing: 2
                        Layout.fillWidth: true
                        Label { text: root.info.name || "—"; font.pixelSize: 24; font.bold: true; color: "#f5f5f5"; elide: Text.ElideRight; Layout.fillWidth: true }
                        Label { text: (root.info.host || "") + " · modèle " + (root.info.model || "?"); color: "#8fa3bf"; font.pixelSize: 12 }
                    }
                    Rectangle {
                        width: 20; height: 20; radius: 10
                        color: root.info.power ? root.info.hex : "#4a4f5a"
                    }
                    Label { text: root.info.power ? "ON" : "OFF"; color: root.info.power ? "#7ee2a8" : "#8fa3bf"; font.bold: true }
                    Switch {
                        id: powerSwitch
                        onToggled: if (!root._syncing) backend.setPower(root.current, checked)
                    }
                }

                RowLayout {
                    Layout.fillWidth: true
                    Layout.fillHeight: true
                    spacing: 24

                    Rectangle {
                        Layout.preferredWidth: 230
                        Layout.preferredHeight: 230
                        color: "#333333"
                        Layout.alignment: Qt.AlignVCenter
                    }

                    ColumnLayout {
                        Layout.fillWidth: true
                        spacing: 18

                        ColumnLayout {
                            Layout.fillWidth: true
                            spacing: 4
                            RowLayout {
                                Layout.fillWidth: true
                                Label { text: "Luminosité"; color: "#c8cfdb" }
                                Item { Layout.fillWidth: true }
                                Label { text: Math.round(brightSlider.value) + " %"; color: "#8fa3bf" }
                            }
                            Slider {
                                id: brightSlider
                                Layout.fillWidth: true
                                from: 1; to: 100; stepSize: 1
                                onMoved: brightTimer.restart()
                                onPressedChanged: if (!pressed) backend.setBrightness(root.current, Math.round(value))
                            }
                        }

                        ColumnLayout {
                            Layout.fillWidth: true
                            spacing: 4
                            visible: !String(root.info.model || "").startsWith("strip")   // les strips sont RGB only
                            RowLayout {
                                Layout.fillWidth: true
                                Label { text: "Température"; color: "#c8cfdb" }
                                Item { Layout.fillWidth: true }
                                Label { text: Math.round(ctSlider.value) + " K"; color: "#8fa3bf" }
                            }
                            Slider {
                                id: ctSlider
                                Layout.fillWidth: true
                                from: 1700; to: 6500; stepSize: 50
                                onMoved: ctTimer.restart()
                                onPressedChanged: if (!pressed) backend.setCt(root.current, Math.round(value))
                            }
                        }

                        Item { Layout.fillHeight: true }

                        Flow {
                            Layout.fillWidth: true
                            spacing: 8
                            Button { text: "Lecture"; onClicked: { backend.setCt(root.current, 4000); backend.setBrightness(root.current, 80) } }
                            Button { text: "Détente"; onClicked: { backend.setCt(root.current, 2700); backend.setBrightness(root.current, 40) } }
                            Button { text: "🌈 Disco"; onClicked: backend.setFlow(root.current, true) }
                            Button { text: "Stop flow"; onClicked: backend.setFlow(root.current, false) }
                            Button { text: "Éteindre"; onClicked: backend.setPower(root.current, false) }
                        }
                    }
                }
            }
        }

        // ---------- panneau détail room ----------
        Rectangle {
            id: roomPane
            Layout.fillWidth: true
            Layout.fillHeight: true
            color: "#171a21"
            radius: 10
            visible: root.tab === "rooms" && root.roomIndex >= 0 && root.currentRoom() !== null

            property var room: root.currentRoom()

            ColumnLayout {
                anchors.fill: parent
                anchors.margins: 18
                spacing: 16

                RowLayout {
                    Layout.fillWidth: true
                    Label { text: "🚪 " + (roomPane.room ? roomPane.room.name : ""); font.pixelSize: 24; font.bold: true; color: "#f5f5f5"; elide: Text.ElideRight; Layout.fillWidth: true }
                    Label { text: (roomPane.room ? roomPane.room.count : 0) + " lampe(s)"; color: "#8fa3bf" }
                    Button { text: "✎ Modifier"; onClicked: root.openRoomDialog(roomPane.room.name, roomPane.room.bulbs) }
                }

                RowLayout {
                    Layout.fillWidth: true
                    spacing: 10
                    Button { text: "Tout ON"; onClicked: backend.roomSetPower(roomPane.room.name, true) }
                    Button { text: "Tout OFF"; onClicked: backend.roomSetPower(roomPane.room.name, false) }
                    Button { text: "🌈 Disco"; onClicked: if (roomPane.room) backend.roomSetFlow(roomPane.room.name, true) }
                    Button { text: "Stop flow"; onClicked: if (roomPane.room) backend.roomSetFlow(roomPane.room.name, false) }
                }

                ColumnLayout {
                    Layout.fillWidth: true
                    spacing: 4
                    RowLayout {
                        Layout.fillWidth: true
                        Label { text: "Luminosité de la room"; color: "#c8cfdb" }
                        Item { Layout.fillWidth: true }
                        Label { text: Math.round(roomBrightSlider.value) + " %"; color: "#8fa3bf" }
                    }
                    Slider {
                        id: roomBrightSlider
                        Layout.fillWidth: true
                        from: 1; to: 100; value: 100
                        onMoved: roomBrightTimer.restart()
                        onPressedChanged: if (!pressed && roomPane.room) backend.roomSetBrightness(roomPane.room.name, Math.round(value))
                    }
                }

                ColumnLayout {
                    Layout.fillWidth: true
                    spacing: 6
                    Label { text: "Couleur de la room"; color: "#c8cfdb" }
                    Flow {
                        Layout.fillWidth: true
                        spacing: 8
                        Repeater {
                            model: ["#FFFFFF", "#FF8800", "#FF0000", "#00FF00", "#00AAFF", "#3366FF", "#FF00FF"]
                            delegate: Rectangle {
                                required property string modelData
                                width: 34; height: 34; radius: 17
                                color: modelData
                                border.color: "#00000088"
                                MouseArea { anchors.fill: parent; onClicked: if (roomPane.room) backend.roomSetColor(roomPane.room.name, modelData) }
                            }
                        }
                    }
                }

                Item { Layout.fillHeight: true }

                Label {
                    Layout.fillWidth: true
                    wrapMode: Text.WordWrap
                    color: "#8fa3bf"; font.pixelSize: 12
                    text: roomPane.room ? roomPane.room.bulbs.join(", ") : ""
                }
            }
        }
    }

    // ---------- dialog création / édition de room ----------
    Dialog {
        id: roomDialog
        modal: true
        title: root.editingRoom === "" ? "Nouvelle room" : "Modifier « " + root.editingRoom + " »"
        standardButtons: Dialog.Ok | Dialog.Cancel
        width: 380
        anchors.centerIn: parent

        ColumnLayout {
            width: parent.width
            spacing: 10
            TextField {
                id: roomNameField
                Layout.fillWidth: true
                placeholderText: "Nom de la room (ex: Salon)"
            }
            Label { text: "Lampes dans la room :"; color: "#c8cfdb" }
            ScrollView {
                Layout.fillWidth: true
                Layout.preferredHeight: 220
                clip: true
                ColumnLayout {
                    width: roomDialog.availableWidth
                    spacing: 4
                    Repeater {
                        model: backend ? backend.bulbsModel : null
                        delegate: CheckBox {
                            required property string host
                            required property string name
                            text: name + "  (" + host + ")"
                            checked: root.dialogHosts.indexOf(host) >= 0
                            onToggled: {
                                let arr = root.dialogHosts.slice()
                                const i = arr.indexOf(host)
                                if (checked && i < 0) arr.push(host)
                                if (!checked && i >= 0) arr.splice(i, 1)
                                root.dialogHosts = arr
                            }
                        }
                    }
                }
            }
        }

        onAccepted: {
            const name = roomNameField.text.trim()
            if (name)
                backend.updateRoom(root.editingRoom, name, root.dialogHosts)
        }
    }

    Component.onCompleted: { root.refreshRooms(); root.refreshInfo() }
}
