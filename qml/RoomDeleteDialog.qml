import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

Dialog {
    id: roomDelDialog
    property var app
    property var backendApi
    property var room
    function tr(key) { return app ? app.tr(key) : key }
    modal: true
    title: tr("del_room_title").replace("{n}", room ? room.name : "")
    standardButtons: Dialog.Ok | Dialog.Cancel
    width: 400
    anchors.centerIn: parent
    Label {
        width: parent.width
        wrapMode: Text.WordWrap
        color: "#c8cfdb"
        text: tr("del_room_msg").replace("{n}", room ? room.name : "")
    }
    onAccepted: if (room) backendApi.deleteRoom(room.name)
}
