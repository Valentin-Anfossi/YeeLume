import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

RowLayout {
    property var app
    property var backendApi
    function tr(key) { return app ? app.tr(key) : key }
    Layout.fillWidth: true
    spacing: 12
    visible: app.settingsCatIndex === 0
    Label { text: tr("language"); color: "#c8cfdb" }
    ComboBox {
        id: langCombo
        model: ["Français", "English"]
        currentIndex: backendApi ? (backendApi.lang === "fr" ? 0 : 1) : 1
        onActivated: backendApi.setLanguage(currentIndex === 0 ? "fr" : "en")
    }
    Item { Layout.fillWidth: true }
}
