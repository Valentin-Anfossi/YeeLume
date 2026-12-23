import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

Rectangle {
    id: scenePane
    property var app
    function tr(key) { return app ? app.tr(key) : key }
    Layout.fillWidth: true
    Layout.fillHeight: true
    color: "#171a21"
    radius: 10
    visible: app.sceneManagerMode
    property var scene: app.sceneIndex >= 0 && app.sceneIndex < app.scenes.length
                        ? app.scenes[app.sceneIndex] : null

    ScrollView {
        id: sceneScroll
        anchors.fill: parent
        anchors.margins: 18
        anchors.bottomMargin: 70
        clip: true
        contentWidth: availableWidth

        ColumnLayout {
            width: sceneScroll.availableWidth
            spacing: 10
            visible: scenePane.scene !== null

            RowLayout {
                Layout.fillWidth: true
                Item {
                    id: sceneNameArea
                    height: 30
                    Layout.preferredWidth: Math.min(Math.max(0, scenePane.width - 80),
                                                   Math.max(120, sceneNameLbl.implicitWidth))
                    Layout.maximumWidth: Math.max(0, scenePane.width - 80)
                    clip: true
                    Label {
                        id: sceneNameLbl
                        visible: !app.editingSceneName
                        anchors.left: parent.left
                        anchors.verticalCenter: parent.verticalCenter
                        width: Math.min(implicitWidth, parent.width)
                        text: scenePane.scene ? scenePane.scene.name : ""
                        font.pixelSize: 24; font.bold: true; color: "#f5f5f5"
                        elide: Text.ElideRight
                    }
                    TextField {
                        id: sceneNameEditor
                        visible: app.editingSceneName
                        anchors.fill: parent
                        font.pixelSize: 18
                        onTextChanged: app.sceneNameError = false
                        onAccepted: app.renameCurrentScene(text)
                        Keys.onEscapePressed: {
                            app.editingSceneName = false
                            app.sceneNameError = false
                        }
                        onActiveFocusChanged: {
                            if (!activeFocus) {
                                app.editingSceneName = false
                                app.sceneNameError = false
                            }
                        }
                    }
                }
                Button {
                    text: "✏️"
                    flat: true
                    Layout.preferredWidth: 32
                    Layout.preferredHeight: 28
                    ToolTip.text: tr("rename")
                    ToolTip.visible: hovered
                    onClicked: {
                        if (scenePane.scene) {
                            sceneNameEditor.text = scenePane.scene.name
                            app.editingSceneName = true
                            app.sceneNameError = false
                            sceneNameEditor.forceActiveFocus()
                            sceneNameEditor.selectAll()
                        }
                    }
                }
                Item { Layout.fillWidth: true }
            }

            Label {
                visible: app.sceneNameError
                Layout.fillWidth: true
                text: tr("scene_name_required")
                color: "#e06060"
                font.pixelSize: 12
                wrapMode: Text.WordWrap
            }

            RowLayout {
                Layout.fillWidth: true
                spacing: 10
                Label { text: tr("scene_target"); color: "#c8cfdb" }
                ComboBox {
                    id: sceneTargetCombo
                    Layout.fillWidth: true
                    model: app.sceneTargets
                    textRole: "label"
                    currentIndex: app.sceneTargetIndex
                    onActivated: {
                        if (!app.sceneSyncing && index >= 0 && index < app.sceneTargets.length) {
                            const target = app.sceneTargets[index]
                            app.sceneDraft.target = {type: target.type, id: target.id}
                            app.sceneTargetIndex = index
                            app.markSceneDirty()
                        }
                    }
                }
            }

            RowLayout {
                Layout.fillWidth: true
                spacing: 10
                Label { text: tr("scene_mode"); color: "#c8cfdb" }
                ComboBox {
                    id: sceneModeCombo
                    model: [tr("mode_preset"), tr("mode_timed")]
                    currentIndex: app.sceneDraft.mode === "timed" ? 1 : 0
                    onActivated: {
                        if (!app.sceneSyncing)
                            app.setSceneMode(index === 1 ? "timed" : "preset")
                    }
                }
                Label {
                    text: tr("mode_music") + " · " + tr("soon")
                    visible: scenePane.width >= 520
                    color: "#667085"
                    font.pixelSize: 11
                    enabled: false
                }
                Label {
                    text: app.sceneIsActive(app.sceneDraft.id) ? "● " + tr("scene_active") : ""
                    color: "#7ee2a8"
                    font.pixelSize: 12
                }
                Item { Layout.fillWidth: true }
            }

            ColumnLayout {
                Layout.fillWidth: true
                spacing: 10
                visible: app.sceneDraft.mode === "timed"

                RowLayout {
                    Layout.fillWidth: true
                    spacing: 8
                    Label { text: tr("scene_end"); color: "#c8cfdb" }
                    ComboBox {
                        id: sceneEndModeCombo
                        model: [tr("end_hold"), tr("end_repeat")]
                        currentIndex: app.sceneDraft.playback && app.sceneDraft.playback.end_mode === "repeat" ? 1 : 0
                        onActivated: if (!app.sceneSyncing) app.setSceneEndMode(index)
                    }
                    Item { Layout.fillWidth: true }
                }

                RowLayout {
                    Layout.fillWidth: true
                    Label { text: tr("steps"); color: "#c8cfdb" }
                    Item { Layout.fillWidth: true }
                }

                Label {
                    Layout.fillWidth: true
                    visible: app.sceneSteps().length === 0
                    text: tr("no_steps")
                    color: "#8fa3bf"
                    horizontalAlignment: Text.AlignHCenter
                    wrapMode: Text.WordWrap
                }

                Repeater {
                    model: app.sceneSteps()
                    delegate: Rectangle {
                        id: sceneStepDelegate
                        required property var modelData
                        required property int index
                        property string stepWheelColor: modelData.color && modelData.color.mode === "rgb" ? modelData.color.value : "#FFFFFF"
                        Layout.fillWidth: true
                        Layout.preferredHeight: sceneStepLayout.implicitHeight + 16
                        radius: 6
                        clip: true
                        color: app.sceneOpenSteps[modelData.id] ? "#202634" : "#1a1d24"

                        ColumnLayout {
                            id: sceneStepLayout
                            anchors.left: parent.left
                            anchors.right: parent.right
                            anchors.top: parent.top
                            anchors.margins: 8
                            spacing: 8

                            RowLayout {
                                Layout.fillWidth: true
                                spacing: 7
                                Button {
                                    text: app.sceneOpenSteps[modelData.id] ? "▾" : "▸"
                                    flat: true
                                    Layout.preferredWidth: 28
                                    onClicked: app.toggleSceneStep(modelData.id)
                                }
                                Label {
                                    text: tr("step") + " " + (index + 1)
                                    color: "#eeeeee"
                                    font.bold: true
                                }
                                Rectangle {
                                    width: 12; height: 12; radius: 6
                                    color: modelData.color && modelData.color.mode === "rgb" ? modelData.color.value : "#F4D35E"
                                }
                                Label {
                                    text: (modelData.on ? tr("on") : tr("off")) + " · " + (Number(modelData.brightness) || 0) + " %"
                                    color: "#8fa3bf"
                                    Layout.fillWidth: true
                                    Layout.minimumWidth: 0
                                    elide: Text.ElideRight
                                }
                                Label { text: tr("step_delay"); color: "#c8cfdb" }
                                SpinBox {
                                    from: 1000; to: 60000; stepSize: 100
                                    editable: true
                                    value: Math.max(1000, Math.min(60000, Number(modelData.delay) || 1000))
                                    Layout.preferredWidth: 125
                                    onValueModified: if (!app.sceneSyncing) app.setSceneStepDelay(index, value)
                                }
                                Label { text: "ms"; color: "#8fa3bf" }
                            }

                            ColumnLayout {
                                id: sceneStepContent
                                Layout.fillWidth: true
                                spacing: 8
                                visible: app.sceneOpenSteps[modelData.id] === true

                                RowLayout {
                                    Layout.fillWidth: true
                                    Label { text: tr("scene_power"); color: "#c8cfdb" }
                                    Item { Layout.fillWidth: true }
                                    Switch {
                                        checked: modelData.on !== undefined ? modelData.on : true
                                        onToggled: if (!app.sceneSyncing && checked !== modelData.on)
                                            app.updateSceneStep(index, "on", checked)
                                    }
                                }

                                ColumnLayout {
                                    Layout.fillWidth: true
                                    spacing: 4
                                    RowLayout {
                                        Layout.fillWidth: true
                                        Label { text: tr("brightness"); color: "#c8cfdb" }
                                        Item { Layout.fillWidth: true }
                                        Label { text: Math.round(sceneStepBrightness.value) + " %"; color: "#8fa3bf" }
                                    }
                                    Slider {
                                        id: sceneStepBrightness
                                        Layout.fillWidth: true
                                        from: 1; to: 100; stepSize: 1
                                        value: modelData.brightness !== undefined ? modelData.brightness : 100
                                        onMoved: if (!app.sceneSyncing)
                                            app.updateSceneStep(index, "brightness", Math.round(value))
                                    }
                                }

                                RowLayout {
                                    Layout.fillWidth: true
                                    spacing: 10
                                    Label { text: tr("scene_color"); color: "#c8cfdb" }
                                    ComboBox {
                                        model: [tr("mode_rgb"), tr("mode_ct")]
                                        currentIndex: modelData.color && modelData.color.mode === "ct" ? 1 : 0
                                        onActivated: {
                                            if (!app.sceneSyncing) {
                                                app.updateSceneStep(index, "color", index === 1
                                                        ? {mode: "ct", value: 4000}
                                                        : {mode: "rgb", value: sceneStepDelegate.stepWheelColor})
                                            }
                                        }
                                    }
                                    Item { Layout.fillWidth: true }
                                }

                                ColorWheel {
                                    Layout.preferredWidth: Math.min(170, scenePane.width * 0.3)
                                    Layout.preferredHeight: Layout.preferredWidth
                                    Layout.alignment: Qt.AlignHCenter
                                    visible: !!modelData.color && modelData.color.mode !== "ct"
                                    centerColor: sceneStepDelegate.stepWheelColor
                                    onColorPicked: (h, s) => {
                                        if (app.sceneSyncing) return
                                        const hex = app.hsvToHex(h, s, 1.0)
                                        app.updateSceneStep(index, "color", {mode: "rgb", value: hex})
                                    }
                                }

                                ColumnLayout {
                                    Layout.fillWidth: true
                                    spacing: 4
                                    visible: !!modelData.color && modelData.color.mode === "ct"
                                    RowLayout {
                                        Layout.fillWidth: true
                                        Label { text: tr("temp"); color: "#c8cfdb" }
                                        Item { Layout.fillWidth: true }
                                        Label { text: Math.round(sceneStepCt.value) + " K"; color: "#8fa3bf" }
                                    }
                                    Slider {
                                        id: sceneStepCt
                                        Layout.fillWidth: true
                                        from: 1700; to: 6500; stepSize: 50
                                        value: modelData.color && modelData.color.mode === "ct" ? modelData.color.value : 4000
                                        onMoved: if (!app.sceneSyncing)
                                            app.updateSceneStep(index, "color", {mode: "ct", value: Math.round(value)})
                                    }
                                }

                                RowLayout {
                                    Layout.fillWidth: true
                                    Item { Layout.fillWidth: true }
                                    Button {
                                        id: sceneStepDeleteBtn
                                        text: "X"
                                        Layout.preferredWidth: 34
                                        Layout.preferredHeight: 28
                                        ToolTip.text: tr("remove_step")
                                        ToolTip.visible: hovered
                                        onClicked: app.removeSceneStep(index)
                                        background: Rectangle {
                                            radius: 6
                                            color: "#2a1a1e"
                                            border.color: "#e06060"
                                            border.width: 1
                                        }
                                        contentItem: Label {
                                            text: sceneStepDeleteBtn.text
                                            color: "#e06060"
                                            font.bold: true
                                            horizontalAlignment: Text.AlignHCenter
                                            verticalAlignment: Text.AlignVCenter
                                        }
                                    }
                                }
                            }
                        }
                    }
                }

                Button {
                    Layout.fillWidth: true
                    text: tr("add_step")
                    onClicked: app.addSceneStep()
                }
            }

            ColumnLayout {
                Layout.fillWidth: true
                spacing: 10
                visible: app.sceneDraft.mode === "preset"

                RowLayout {
                    Layout.fillWidth: true
                    Label { text: tr("scene_power"); color: "#c8cfdb" }
                    Item { Layout.fillWidth: true }
                    Switch {
                        id: scenePowerSwitch
                        checked: app.sceneEditState.on !== undefined ? app.sceneEditState.on : true
                        onToggled: {
                            if (!app.sceneSyncing)
                                app.updateSceneEdit("on", checked)
                        }
                    }
                }

                ColumnLayout {
                    Layout.fillWidth: true
                    spacing: 4
                    RowLayout {
                        Layout.fillWidth: true
                        Label { text: tr("brightness"); color: "#c8cfdb" }
                        Item { Layout.fillWidth: true }
                        Label {
                            text: Math.round(sceneBrightnessSlider.value) + " %"
                            color: "#8fa3bf"
                        }
                    }
                    Slider {
                        id: sceneBrightnessSlider
                        Layout.fillWidth: true
                        from: 1; to: 100; stepSize: 1
                        value: app.sceneEditState.brightness !== undefined ? app.sceneEditState.brightness : 100
                        onMoved: {
                            if (!app.sceneSyncing)
                                app.updateSceneEdit("brightness", Math.round(value))
                        }
                    }
                }

                RowLayout {
                    Layout.fillWidth: true
                    spacing: 10
                    Label { text: tr("scene_color"); color: "#c8cfdb" }
                    ComboBox {
                        id: sceneColorMode
                        model: [tr("mode_rgb"), tr("mode_ct")]
                        currentIndex: app.sceneEditState.color && app.sceneEditState.color.mode === "ct" ? 1 : 0
                        onActivated: {
                            if (!app.sceneSyncing) {
                                app.updateSceneEdit("color", index === 1
                                        ? {mode: "ct", value: 4000}
                                        : {mode: "rgb", value: app.sceneWheelColor})
                            }
                        }
                    }
                    Item { Layout.fillWidth: true }
                }

                ColorWheel {
                    id: sceneWheel
                    Layout.preferredWidth: Math.min(170, scenePane.width * 0.3)
                    Layout.preferredHeight: Layout.preferredWidth
                    Layout.alignment: Qt.AlignHCenter
                    visible: !!app.sceneEditState.color && app.sceneEditState.color.mode !== "ct"
                    centerColor: app.sceneWheelColor
                    onColorPicked: (h, s) => {
                        if (app.sceneSyncing) return
                        const hex = app.hsvToHex(h, s, 1.0)
                        app.sceneWheelColor = hex
                        app.updateSceneEdit("color", {mode: "rgb", value: hex})
                    }
                }

                ColumnLayout {
                    Layout.fillWidth: true
                    spacing: 4
                    visible: !!app.sceneEditState.color && app.sceneEditState.color.mode === "ct"
                    RowLayout {
                        Layout.fillWidth: true
                        Label { text: tr("temp"); color: "#c8cfdb" }
                        Item { Layout.fillWidth: true }
                        Label {
                            text: Math.round(sceneCtSlider.value) + " K"
                            color: "#8fa3bf"
                        }
                    }
                    Slider {
                        id: sceneCtSlider
                        Layout.fillWidth: true
                        from: 1700; to: 6500; stepSize: 50
                        value: app.sceneEditState.color && app.sceneEditState.color.mode === "ct" ? app.sceneEditState.color.value : 4000
                        onMoved: {
                            if (!app.sceneSyncing)
                                app.updateSceneEdit("color", {mode: "ct", value: Math.round(value)})
                        }
                    }
                }

            }

            Item { Layout.fillHeight: true }
        }
    }

    RowLayout {
        anchors.left: parent.left
        anchors.right: parent.right
        anchors.bottom: parent.bottom
        anchors.leftMargin: 18
        anchors.rightMargin: 18
        anchors.bottomMargin: 18
        height: 40
        spacing: 8
        visible: scenePane.scene !== null
        Button {
            text: tr("scene_save")
            enabled: app.sceneDirty
            onClicked: app.saveCurrentScene()
        }
        Button {
            text: tr("scene_apply")
            highlighted: true
            onClicked: app.applyCurrentScene()
        }
        Button {
            text: tr("scene_stop")
            visible: app.sceneIsActive(app.sceneDraft.id)
            onClicked: app.stopCurrentScene()
        }
        Item { Layout.fillWidth: true }
    }

    Label {
        anchors.centerIn: parent
        visible: scenePane.scene === null
        text: tr("no_scenes")
        horizontalAlignment: Text.AlignHCenter
        color: "#8fa3bf"
    }
}
