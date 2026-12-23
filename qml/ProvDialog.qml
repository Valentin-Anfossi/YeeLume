import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

Dialog {
    id: provDialog
    property var app
    property var backendApi
    function tr(key) { return app ? app.tr(key) : key }
    modal: true
    title: tr("prov_title")
    width: 480
    anchors.centerIn: parent
    property var aps: []
    property string log: ""
    property bool busy: false
    property int sel: -1
    property int step: 0            // 0 = scan AP, 1 = WiFi + pair, 2 = résultat
    property string lampIp: ""
    property bool resultOk: false

    onOpened: { aps = []; log = ""; sel = -1; busy = false; step = 0; lampIp = ""; resultOk = false }

    ColumnLayout {
        width: parent.width
        spacing: 8

        // ---- étape 0 : instructions + scan des AP ----
        ColumnLayout {
            visible: provDialog.step === 0
            Layout.fillWidth: true
            spacing: 8
            Label {
                Layout.fillWidth: true
                text: tr("prov_hint"); wrapMode: Text.WordWrap
                color: "#8fa3bf"; font.pixelSize: 12
            }
            Label {
                Layout.fillWidth: true
                text: tr("prov_note"); wrapMode: Text.WordWrap
                color: "#e0a060"; font.pixelSize: 12
            }
            RowLayout {
                Layout.fillWidth: true
                Button {
                    text: tr("prov_scan")
                    enabled: !provDialog.busy
                    onClicked: backendApi.scanAps()
                }
                BusyIndicator { running: provDialog.busy; visible: provDialog.busy; implicitWidth: 24; implicitHeight: 24 }
                Item { Layout.fillWidth: true }
            }
            ListView {
                Layout.fillWidth: true
                Layout.preferredHeight: Math.min(110, Math.max(30, 28 * provDialog.aps.length))
                clip: true
                model: provDialog.aps
                delegate: Rectangle {
                    required property string modelData
                    required property int index
                    width: ListView.view.width; height: 28; radius: 6
                    color: provDialog.sel === index ? "#2b3a55" : "transparent"
                    Label { anchors.centerIn: parent; text: modelData; color: "#eeeeee" }
                    MouseArea { anchors.fill: parent; onClicked: provDialog.sel = index }
                }
                Label {
                    visible: provDialog.aps.length === 0 && !provDialog.busy
                    anchors.centerIn: parent
                    text: tr("prov_no_ap"); color: "#8fa3bf"; font.pixelSize: 11
                    horizontalAlignment: Text.AlignHCenter; width: parent.width
                }
            }
            Button {
                text: tr("prov_join")
                enabled: provDialog.sel >= 0 && !provDialog.busy
                onClicked: backendApi.joinAp(provDialog.aps[provDialog.sel])
            }
        }

        // ---- étape 1 : WiFi + pair ----
        ColumnLayout {
            visible: provDialog.step === 1
            Layout.fillWidth: true
            spacing: 8
            opacity: provDialog.busy ? 0.45 : 1.0
            Label {
                Layout.fillWidth: true
                text: tr("prov_conn_ap").replace("{ip}", provDialog.lampIp)
                wrapMode: Text.WordWrap; color: "#7ee2a8"; font.pixelSize: 12
            }
            Label { text: tr("prov_step_wifi"); color: "#c8cfdb"; font.pixelSize: 12 }
            TextField { id: provSsid; Layout.fillWidth: true; placeholderText: tr("prov_ssid"); enabled: !provDialog.busy }
            TextField { id: provPsk; Layout.fillWidth: true; placeholderText: tr("prov_psk"); echoMode: TextInput.Password; enabled: !provDialog.busy }
            RowLayout {
                Layout.fillWidth: true
                Button {
                    text: tr("prov_pair")
                    enabled: !provDialog.busy && provSsid.text.trim().length > 0
                    onClicked: backendApi.runOnboard(provSsid.text.trim(), provPsk.text)
                }
                BusyIndicator { running: provDialog.busy; visible: provDialog.busy; implicitWidth: 24; implicitHeight: 24 }
                Label { visible: provDialog.busy; text: tr("prov_wait"); color: "#8fa3bf"; font.pixelSize: 12 }
                Item { Layout.fillWidth: true }
            }
        }

        // ---- étape 2 : résultat ----
        ColumnLayout {
            visible: provDialog.step === 2
            Layout.fillWidth: true
            spacing: 8
            Label {
                Layout.fillWidth: true
                text: provDialog.resultOk ? tr("prov_success") : tr("prov_done_fail")
                wrapMode: Text.WordWrap; font.pixelSize: 14; font.bold: true
                color: provDialog.resultOk ? "#7ee2a8" : "#e06060"
            }
            Button { text: tr("prov_close"); onClicked: provDialog.close() }
        }

        // log toujours visible en bas
        ScrollView {
            Layout.fillWidth: true
            Layout.preferredHeight: 90
            clip: true
            visible: provDialog.log.length > 0
            Label {
                text: provDialog.log; wrapMode: Text.WordWrap
                color: "#8fa3bf"; font.pixelSize: 11
                width: provDialog.width - 24
            }
        }
    }
}
