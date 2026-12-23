import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

Rectangle {
    id: sidebar
    property var app
    property var backendApi
    signal addLampRequested()
    function tr(key) { return app ? app.tr(key) : key }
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
            visible: !app.settingsMode
            Button {
                text: tr("tab_bulbs")
                Layout.fillWidth: true
                highlighted: app.tab === "bulbs"
                onClicked: app.tab = "bulbs"
            }
            Button {
                text: tr("tab_rooms")
                Layout.fillWidth: true
                highlighted: app.tab === "rooms"
                onClicked: { app.tab = "rooms"; app.refreshRooms() }
            }
        }

        // ----- liste des lampes -----
        ListView {
            id: list
            Layout.fillWidth: true
            Layout.fillHeight: true
            visible: !app.settingsMode && app.tab === "bulbs"
            clip: true
            model: app.bulbList
            currentIndex: app.displayIndexForRow(app.current)
            delegate: Rectangle {
                id: del
                required property int index
                required property int backendRow
                required property string name
                required property string host
                required property bool online
                required property bool pending
                required property bool power
                required property int bright
                required property string hex
                width: list.width - 12
                height: 66
                radius: 8
                opacity: online ? 1.0 : 0.55
                color: online && list.currentIndex === index ? "#2b3a55" : (index % 2 ? "#1a1d24" : "#171a21")
                // MouseArea de sélection en PREMIER (dessous en z-order)
                // sinon il recouvre les boutons/éditeurs et avale leurs clics
                MouseArea {
                    anchors.fill: parent
                    enabled: online
                    onClicked: { app.current = del.backendRow; app.refreshInfo() }
                }
                RowLayout {
                    anchors.fill: parent
                    anchors.margins: 10
                    spacing: 10
                    Item {
                        width: 22; height: 22
                        // halo (glow cheap, pas d'effet GPU) + pastille or flashy
                        Rectangle {
                            anchors.fill: parent; radius: 11
                            color: power ? "#55FFD700" : "transparent"
                        }
                        Rectangle {
                            anchors.centerIn: parent
                            width: 14; height: 14; radius: 7
                            color: power ? "#FFE135" : "#4a4f5a"
                            border.color: power ? "#FFF7AE" : "#00000066"
                            border.width: power ? 2 : 1
                        }
                        // clic sur la pastille = toggle on/off de la lampe
                        MouseArea {
                            anchors.fill: parent
                            enabled: online && !pending
                            onClicked: backendApi.togglePower(del.backendRow)
                        }
                    }
                    ColumnLayout {
                        spacing: 2
                        Layout.fillWidth: true
                        RowLayout {
                            Layout.fillWidth: true
                            Layout.fillHeight: true
                            spacing: 4
                            Label {
                                text: name
                                color: online ? "#eeeeee" : "#707680"
                                font.bold: true; elide: Text.ElideRight
                                Layout.fillWidth: true
                                Layout.minimumWidth: 0
                                verticalAlignment: Text.AlignVCenter
                                Layout.fillHeight: true
                            }
                            Label {
                                text: app.roomSuffixForHost(host).trim()
                                visible: text.length > 0
                                color: "#8fa3bf"
                                font.pixelSize: 11
                                elide: Text.ElideRight
                                Layout.minimumWidth: 0
                                Layout.preferredWidth: Math.min(implicitWidth, del.width * 0.65)
                                Layout.maximumWidth: del.width * 0.65
                                verticalAlignment: Text.AlignVCenter
                                Layout.fillHeight: true
                            }
                        }
                        Label {
                            text: !online ? tr("offline") : host + " · " + (power ? (tr("on") + " · " + bright + "%") : tr("off"))
                            color: "#8fa3bf"; font.pixelSize: 11
                            elide: Text.ElideRight
                            Layout.fillWidth: true
                        }
                    }
                }
            }
            Label {
                visible: app.bulbList.length === 0
                anchors.centerIn: parent
                text: tr("no_bulbs")
                horizontalAlignment: Text.AlignHCenter
                color: "#8fa3bf"
            }
        }

        // ----- liste des rooms -----
        ListView {
            id: roomsList
            Layout.fillWidth: true
            Layout.fillHeight: true
            visible: !app.settingsMode && app.tab === "rooms"
            clip: true
            model: app.rooms
            currentIndex: app.roomIndex
            delegate: Rectangle {
                id: rdel
                required property int index
                required property string name
                required property string emoji
                required property int count
                required property var bulbs
                width: roomsList.width - 12
                height: 58
                radius: 8
                color: roomsList.currentIndex === index ? "#2b3a55" : (index % 2 ? "#1a1d24" : "#171a21")
                // sélection en dessous en z-order pour laisser passer les clics aux boutons
                MouseArea {
                    anchors.fill: parent
                    onClicked: { app.roomIndex = rdel.index; app.updateRoomWheel() }
                }
                ColumnLayout {
                    anchors.fill: parent
                    anchors.margins: 8
                    spacing: 2
                    Label {
                        text: (emoji || "🚪") + " " + name + " (" + count + ")"
                        color: "#eeeeee"
                        elide: Text.ElideRight
                        Layout.fillWidth: true
                        verticalAlignment: Text.AlignVCenter
                        Layout.fillHeight: true
                    }
                }
            }
            Label {
                visible: roomsList.count === 0
                anchors.centerIn: parent
                text: tr("no_rooms")
                horizontalAlignment: Text.AlignHCenter
                color: "#8fa3bf"
            }
        }

        Button {
            Layout.fillWidth: true
            visible: !app.settingsMode && app.tab === "rooms"
            text: tr("new_room")
            onClicked: app.openRoomDialog("", "🚪", [])
        }

        Button {
            Layout.fillWidth: true
            visible: !app.settingsMode && app.tab === "rooms"
            text: tr("scene_manager")
            onClicked: app.openSceneManager()
        }

        Button {
            Layout.fillWidth: true
            visible: !app.settingsMode && app.tab === "bulbs"
            text: tr("add_lamp")
            onClicked: addLampRequested()
        }

        // ----- catégories de settings (colonne de gauche en mode settings) -----
        ListView {
            id: catList
            Layout.fillWidth: true
            Layout.fillHeight: true
            visible: app.settingsMode && !app.sceneManagerMode
            clip: true
            model: app.settingsCategories
            currentIndex: app.settingsCatIndex
            delegate: Rectangle {
                required property int index
                required property string modelData
                width: catList.width - 12
                height: 40
                radius: 8
                color: app.settingsCatIndex === index ? "#2b3a55" : (index % 2 ? "#1a1d24" : "#171a21")
                Label { anchors.centerIn: parent; text: tr(modelData); color: "#eeeeee" }
                MouseArea { anchors.fill: parent; onClicked: app.settingsCatIndex = index }
            }
        }

        // ----- liste des scenes (Scene manager) -----
        ListView {
            id: scenesList
            Layout.fillWidth: true
            Layout.fillHeight: true
            visible: app.sceneManagerMode
            clip: true
            model: app.scenes
            currentIndex: app.sceneIndex
            delegate: Rectangle {
                id: sceneDel
                required property int index
                required property string id
                required property string name
                width: scenesList.width - 12
                height: 58
                radius: 8
                color: app.sceneIndex === index ? "#2b3a55" : (index % 2 ? "#1a1d24" : "#171a21")
                MouseArea {
                    anchors.fill: parent
                    onClicked: app.selectScene(sceneDel.index)
                }
                ColumnLayout {
                    anchors.fill: parent
                    anchors.margins: 8
                    spacing: 2
                    Label {
                        text: (app.sceneIsActive(id) ? "● " : "") + name
                        color: app.sceneIsActive(id) ? "#7ee2a8" : "#eeeeee"
                        elide: Text.ElideRight
                        Layout.fillWidth: true
                        verticalAlignment: Text.AlignVCenter
                        Layout.fillHeight: true
                    }
                }
            }
            Label {
                visible: scenesList.count === 0
                anchors.centerIn: parent
                text: tr("no_scenes")
                horizontalAlignment: Text.AlignHCenter
                color: "#8fa3bf"
            }
        }

        Button {
            Layout.fillWidth: true
            visible: app.sceneManagerMode
            text: tr("new_scene")
            onClicked: app.createScene()
        }

        // ----- bouton settings en bas à gauche -----
        Button {
            Layout.fillWidth: true
            text: app.settingsMode ? tr("back") : tr("settings")
            onClicked: {
                if (app.sceneManagerMode) app.closeSceneManager()
                else app.settingsMode = !app.settingsMode
            }
        }
    }
}
