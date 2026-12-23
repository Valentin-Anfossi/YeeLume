import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

ColumnLayout {
    property var app
    property var backendApi
    function tr(key) { return app ? app.tr(key) : key }
    Layout.fillWidth: true
    spacing: 14
    visible: app.settingsCatIndex === 1

    RowLayout {
        Layout.fillWidth: true
        spacing: 12
        Label { text: tr("effect"); color: "#c8cfdb" }
        ComboBox {
            id: effectCombo
            objectName: "effectCombo"
            model: [tr("effect_smooth"), tr("effect_sudden")]
            currentIndex: backendApi && backendApi.effect === "sudden" ? 1 : 0
            onActivated: (index) => {
                if (backendApi) backendApi.setEffect(index === 1 ? "sudden" : "smooth")
            }
        }
        Item { Layout.fillWidth: true }
    }

    ColumnLayout {
        Layout.fillWidth: true
        spacing: 4
        RowLayout {
            Layout.fillWidth: true
            Label { text: tr("duration"); color: "#c8cfdb" }
            Item { Layout.fillWidth: true }
            Label {
                text: Math.round(advancedDurationSlider.value) + " ms"
                color: "#8fa3bf"
            }
        }
        Slider {
            id: advancedDurationSlider
            objectName: "advancedDurationSlider"
            Layout.fillWidth: true
            from: 100
            to: 1000
            stepSize: 50
            value: backendApi ? backendApi.duration : 400
            onMoved: if (!pressed && backendApi) backendApi.setDuration(Math.round(value))
            onPressedChanged: if (!pressed && backendApi) backendApi.setDuration(Math.round(value))
        }
    }

    Label {
        Layout.fillWidth: true
        text: tr("advanced_effect_hint")
        wrapMode: Text.WordWrap
        color: "#8fa3bf"
        font.pixelSize: 12
    }
}
