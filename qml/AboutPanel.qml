import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

ColumnLayout {
    property var app
    function tr(key) { return app ? app.tr(key) : key }
    Layout.fillWidth: true
    spacing: 10
    visible: app.settingsCatIndex === 3
    AppTitle {}
    Label { text: tr("made_by"); color: "#c8cfdb"; font.pixelSize: 14 }
    Label {
        text: '<a href="https://github.com/Valentin-Anfossi/YeeLume" style="color:#7aa2f7; text-decoration:none">github.com/Valentin-Anfossi/YeeLume</a>'
        onLinkActivated: (link) => Qt.openUrlExternally(link)
        font.pixelSize: 13
    }
    Item { Layout.fillHeight: true }
}
