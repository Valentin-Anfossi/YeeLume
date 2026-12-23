import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

ColumnLayout {
    id: diagnosticPanel
    property var app
    function tr(key) { return app ? app.tr(key) : key }
    objectName: "diagnosticPanel"
    Layout.fillWidth: true
    Layout.fillHeight: true
    spacing: 8
    visible: app.settingsCatIndex === 2

    RowLayout {
        Layout.fillWidth: true
        spacing: 10
        Label { text: tr("diagnostic_lamp"); color: "#c8cfdb" }
        ComboBox {
            id: diagnosticLampCombo
            objectName: "diagnosticLampCombo"
            Layout.fillWidth: true
            model: app.bulbList
            textRole: "label"
            currentIndex: app.displayIndexForRow(app.diagnosticRow)
            enabled: !app.diagnosticBusy && app.bulbList.length > 0
            onActivated: {
                if (index >= 0 && index < app.bulbList.length)
                    app.diagnosticRow = app.bulbList[index].backendRow
            }
        }
    }

    Label {
        Layout.fillWidth: true
        visible: app.bulbList.length === 0
        text: tr("diagnostic_no_lamp")
        color: "#e0a060"
        font.pixelSize: 11
    }

    RowLayout {
        Layout.fillWidth: true
        spacing: 10
        Label { text: tr("diagnostic_command"); color: "#c8cfdb" }
        ComboBox {
            id: diagnosticCommandCombo
            objectName: "diagnosticCommandCombo"
            Layout.fillWidth: true
            model: app.diagnosticPresets
            textRole: "label"
            currentIndex: app.diagnosticCommandIndex
            enabled: !app.diagnosticBusy
            onActivated: app.applyDiagnosticPreset(index)
        }
    }

    RowLayout {
        Layout.fillWidth: true
        spacing: 10
        Label { text: tr("diagnostic_method"); color: "#c8cfdb" }
        TextField {
            id: diagnosticMethodField
            objectName: "diagnosticMethodField"
            Layout.fillWidth: true
            text: app.diagnosticMethod
            enabled: !app.diagnosticBusy
            font.family: "monospace"
            onTextEdited: app.diagnosticMethod = text
        }
    }

    RowLayout {
        Layout.fillWidth: true
        spacing: 10
        Label { text: tr("diagnostic_params"); color: "#c8cfdb" }
        TextField {
            id: diagnosticParamsField
            objectName: "diagnosticParamsField"
            Layout.fillWidth: true
            text: app.diagnosticParamsText
            enabled: !app.diagnosticBusy
            font.family: "monospace"
            font.pixelSize: 11
            onTextEdited: app.diagnosticParamsText = text
        }
    }

    Label {
        Layout.fillWidth: true
        text: tr("diagnostic_hint")
        color: "#e0a060"
        font.pixelSize: 11
        wrapMode: Text.WordWrap
    }

    RowLayout {
        Layout.fillWidth: true
        spacing: 8
        Button {
            text: tr("diagnostic_send")
            highlighted: true
            enabled: !app.diagnosticBusy && app.diagnosticRow >= 0
            onClicked: app.runDiagnostic()
        }
        BusyIndicator {
            running: app.diagnosticBusy
            visible: app.diagnosticBusy
            Layout.preferredWidth: 24
            Layout.preferredHeight: 24
        }
        Label {
            text: tr("diagnostic_busy")
            visible: app.diagnosticBusy
            color: "#8fa3bf"
            font.pixelSize: 11
        }
        Item { Layout.fillWidth: true }
        Button {
            text: tr("diagnostic_clear")
            enabled: app.diagnosticLogs.length > 0 && !app.diagnosticBusy
            onClicked: app.diagnosticLogs = []
        }
    }

    Label {
        text: tr("diagnostic_logs")
        color: "#c8cfdb"
        font.pixelSize: 12
    }

    Rectangle {
        Layout.fillWidth: true
        Layout.fillHeight: true
        Layout.minimumHeight: 70
        color: "#10131a"
        radius: 6
        border.color: "#2a2e37"
        border.width: 1

        ListView {
            id: diagnosticLogList
            objectName: "diagnosticLogList"
            anchors.fill: parent
            anchors.margins: 6
            clip: true
            model: app.diagnosticLogs
            spacing: 4
            onCountChanged: positionViewAtEnd()

            delegate: Rectangle {
                required property var modelData
                width: diagnosticLogList.width
                height: diagnosticLogLabel.implicitHeight + 8
                color: "#171a21"
                radius: 4

                Label {
                    id: diagnosticLogLabel
                    anchors.left: parent.left
                    anchors.right: parent.right
                    anchors.top: parent.top
                    anchors.margins: 4
                    text: app.formatDiagnosticLog(modelData)
                    color: app.diagnosticLogColor(modelData)
                    font.family: "monospace"
                    font.pixelSize: 11
                    wrapMode: Text.WrapAnywhere
                }
            }

            Label {
                anchors.centerIn: parent
                visible: app.diagnosticLogs.length === 0
                text: tr("diagnostic_empty")
                color: "#667085"
                font.pixelSize: 12
                horizontalAlignment: Text.AlignHCenter
                wrapMode: Text.WordWrap
            }
        }
    }
}
