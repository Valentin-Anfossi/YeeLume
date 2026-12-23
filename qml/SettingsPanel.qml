import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

Rectangle {
    id: settingsPane
    property var appRoot
    property var backendService
    function tr(key) { return appRoot ? appRoot.tr(key) : key }
    Layout.fillWidth: true
    Layout.fillHeight: true
    color: "#171a21"
    radius: 10
    visible: appRoot.settingsMode && !appRoot.sceneManagerMode

    ColumnLayout {
        anchors.fill: parent
        anchors.margins: 18
        spacing: 16

        Label { text: tr("settings"); font.pixelSize: 24; font.bold: true; color: "#f5f5f5" }
        Label { text: tr(appRoot.settingsCategories[appRoot.settingsCatIndex] || "general"); font.pixelSize: 16; color: "#c8cfdb" }

        // ---- catégorie Général ----
        GeneralSettings {
            app: appRoot
            backendApi: backendService
        }

        // ---- catégorie Advanced ----
        AdvancedSettings {
            app: appRoot
            backendApi: backendService
        }

        // ---- catégorie Diagnostic ----
        DiagnosticPanel {
            id: diagnosticPanel
            app: appRoot
        }

        // ---- catégorie À propos ----
        AboutPanel {
            app: appRoot
        }

        Item { Layout.fillHeight: true }
    }
}
