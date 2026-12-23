import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

Rectangle {
    property var app
    property var backendApi
    function tr(key) { return app ? app.tr(key) : key }
    height: 58
    color: "#1a1d24"
    RowLayout {
        anchors.fill: parent
        anchors.leftMargin: 14
        anchors.rightMargin: 14
        AppTitle {}
        Label {
            text: app.status
            color: "#8fa3bf"
            font.pixelSize: 12
            Layout.fillWidth: true
            elide: Text.ElideRight
        }
        Button { text: "🔄 " + tr("refresh"); onClicked: { backendApi.discover(); backendApi.refresh() } }
        Button { text: tr("all_on"); onClicked: backendApi.allOn() }
        Button { text: tr("all_off"); onClicked: backendApi.allOff() }
    }
}
