import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

Dialog {
    id: roomDialog
    property var app
    property var backendApi
    function tr(key) { return app ? app.tr(key) : key }
    function setName(value) { roomNameField.text = value || "" }
    modal: true
    title: app.editingRoom === "" ? tr("new_room_title") : tr("edit_room_title").replace("{n}", app.editingRoom)
    width: 380
    anchors.centerIn: parent
    // boutons custom : on garde le dialog ouvert si le nom est vide
    footer: RowLayout {
        spacing: 8
        Item { Layout.fillWidth: true }
        Button {
            text: tr("cancel")
            onClicked: roomDialog.close()
        }
        Button {
            text: tr("ok")
            highlighted: true
            onClicked: {
                const name = roomNameField.text.trim()
                if (name) {
                    roomNameError.visible = false
                    backendApi.updateRoom(app.editingRoom, name, app.dialogEmoji, app.dialogHosts)
                    roomDialog.close()
                } else {
                    roomNameError.visible = true   // garde-fou : pas de room sans nom
                }
            }
        }
    }

    ColumnLayout {
        width: parent.width
        spacing: 10
        TextField {
            id: roomNameField
            Layout.fillWidth: true
            placeholderText: tr("room_name_ph")
            onTextChanged: roomNameError.visible = false
        }
        Label {
            id: roomNameError
            visible: false
            Layout.fillWidth: true
            wrapMode: Text.WordWrap
            color: "#e06060"
            font.pixelSize: 12
            text: tr("room_name_required")
        }
        Label { text: tr("emoji_label"); color: "#c8cfdb" }
        Flow {
            Layout.fillWidth: true
            spacing: 6
            Repeater {
                model: app.roomEmojis
                delegate: Button {
                    required property string modelData
                    text: modelData
                    flat: true
                    highlighted: app.dialogEmoji === modelData
                    font.pixelSize: 18
                    implicitWidth: 40
                    implicitHeight: 36
                    onClicked: app.dialogEmoji = modelData
                }
            }
        }
        Label { text: tr("bulbs_in_room"); color: "#c8cfdb" }
        ScrollView {
            Layout.fillWidth: true
            Layout.preferredHeight: 220
            clip: true
            ColumnLayout {
                width: roomDialog.availableWidth
                spacing: 4
                Repeater {
                    model: backendApi ? backendApi.bulbsModel : null
                    delegate: CheckBox {
                        required property string host
                        required property string name
                        text: name + "  (" + host + ")"
                        checked: app.dialogHosts.indexOf(host) >= 0
                        onToggled: {
                            let arr = app.dialogHosts.slice()
                            const i = arr.indexOf(host)
                            if (checked && i < 0) arr.push(host)
                            if (!checked && i >= 0) arr.splice(i, 1)
                            app.dialogHosts = arr
                        }
                    }
                }
            }
        }
    }

}
