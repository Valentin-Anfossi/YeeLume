import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

ApplicationWindow {
    id: root
    width: 940
    height: 600
    minimumWidth: 720      // évite que les contrôles sortent du cadre en fenêtre étroite
    minimumHeight: 470
    visible: true
    title: "YeeLume"
    color: "#12141a"

    property int current: 0
    property var info: ({})
    property string status: ""
    property string pendingHex: "#FFFFFF"
    property bool _syncing: false
    property int langVersion: 0
    property int onlineCount: 0   // lampes actuellement en ligne
    property var bulbList: []     // vue triée : rooms/noms, puis offline à la fin
    property bool editingName: false   // édition inline du nom dans la card
    property var quickColors: []   // quick colors de la room (persistées en config)

    function displayIndexForRow(row) {
        for (let i = 0; i < root.bulbList.length; i++) {
            if (root.bulbList[i].backendRow === row)
                return i
        }
        return -1
    }

    function compareText(a, b) {
        const aa = (a || "").toLowerCase()
        const bb = (b || "").toLowerCase()
        if (aa < bb) return -1
        if (aa > bb) return 1
        return 0
    }

    function compareBulbItems(a, b) {
        // Les lampes sans room passent après les groupes de rooms.
        if (a.hasRoom !== b.hasRoom)
            return a.hasRoom ? -1 : 1
        if (a.hasRoom) {
            const roomOrder = root.compareText(a.roomSortKey, b.roomSortKey)
            if (roomOrder !== 0) return roomOrder
        }
        const nameOrder = root.compareText(a.name, b.name)
        if (nameOrder !== 0) return nameOrder
        return root.compareText(a.host, b.host)
    }

    function recountOnline() {
        if (!backend) { root.onlineCount = 0; root.bulbList = []; return }
        const n = backend.bulbsModel.rowCount()
        const online = [], offline = []
        for (let i = 0; i < n; i++) {
            const info = backend.bulbInfo(i)
            const roomNames = root.roomNamesForHost(info.host)
            // Une lampe multi-room reste unique : sa première room alphabétique
            // détermine son groupe, tandis que le suffixe affiche toutes ses rooms.
            const sortedRoomNames = roomNames.slice().sort(function(a, b) {
                return root.compareText(a, b)
            })
            const item = {
                backendRow: i,
                name: info.name,
                host: info.host,
                online: info.online,
                pending: info.pending === true,
                power: info.power,
                bright: info.bright,
                hex: info.hex,
                hasRoom: sortedRoomNames.length > 0,
                roomSortKey: sortedRoomNames.length ? sortedRoomNames[0] : ""
            }
            if (info.online)
                online.push(item)
            else
                offline.push(item)
        }
        online.sort(function(a, b) { return root.compareBulbItems(a, b) })
        offline.sort(function(a, b) { return root.compareBulbItems(a, b) })
        root.onlineCount = online.length
        root.bulbList = online.concat(offline)
        // Si la sélection courante est offline, prendre la première lampe de la
        // vue triée (et non la première ligne du modèle backend).
        const first = online.length ? online[0].backendRow : -1
        if (root.onlineCount > 0 && root.current >= 0 && root.current < n && !backend.bulbInfo(root.current).online)
            root.current = first
        root.refreshInfo()
    }

    // tr(key): binding dépend de langVersion pour se réévaluer au changement de langue
    function tr(key) { return (root.langVersion, backend ? backend.t(key) : key) }

    property string tab: "bulbs"          // "bulbs" | "rooms"
    property int roomIndex: -1
    property string editingRoom: ""       // "" = création
    property var dialogHosts: []
    property string dialogEmoji: "🚪"
    property var roomEmojis: ["🚪", "💡", "🛋️", "🛏️", "🍽️", "🌙", "⭐", "🎮", "🌿", "🔥"]
    property string pendingRoomHex: "#FFFFFF"
    property color roomWheelColor: "#FFFFFF"

    // mode settings
    property bool settingsMode: false
    property var settingsCategories: ["general", "advanced", "about"]
    property int settingsCatIndex: 0

    // Scene manager : settingsMode masque la navigation normale, ce flag
    // sélectionne la liste et le panneau de scenes à la place de Settings.
    property bool sceneManagerMode: false
    property var scenes: []
    property int sceneIndex: -1
    property bool editingSceneName: false
    property bool sceneNameError: false
    property var sceneDraft: ({})
    property var sceneTargets: []
    property int sceneTargetIndex: 0
    property bool sceneDirty: false
    property bool sceneSyncing: false
    property var activeSceneIds: []
    property color sceneWheelColor: "#FFFFFF"
    property var sceneEditState: ({})   // simple ou keyframe sélectionnée (copie de travail)
    property int sceneKeyframeIndex: 0

    function updateRoomWheel() {
        const r = root.currentRoom()
        if (!r || !r.bulbs || r.bulbs.length === 0) { root.roomWheelColor = "#FFFFFF"; return }
        const row = backend.rowOfHost(r.bulbs[0])
        root.roomWheelColor = row >= 0 ? backend.bulbInfo(row).hex : "#FFFFFF"
    }
    property var rooms: []

    function roomNamesForHost(host) {
        const names = []
        for (let i = 0; i < root.rooms.length; i++) {
            const room = root.rooms[i]
            if ((room.bulbs || []).indexOf(host) >= 0)
                names.push(room.name)
        }
        return names
    }

    function roomSuffixForHost(host) {
        const names = root.roomNamesForHost(host)
        return names.length ? " (" + names.join(", ") + ")" : ""
    }

    function hsvToHex(h, s, v) {
        const c = v * s
        const x = c * (1 - Math.abs(((h / 60) % 2) - 1))
        const m = v - c
        let r = 0, g = 0, b = 0
        if (h < 60) { r = c; g = x }
        else if (h < 120) { r = x; g = c }
        else if (h < 180) { g = c; b = x }
        else if (h < 240) { g = x; b = c }
        else if (h < 300) { r = x; b = c }
        else { r = c; b = x }
        const to2 = (n) => Math.round((n + m) * 255).toString(16).padStart(2, "0")
        return ("#" + to2(r) + to2(g) + to2(b)).toUpperCase()
    }

    function refreshInfo() {
        if (!backend || root.current < 0 || root.current >= backend.bulbsModel.rowCount()) return
        root._syncing = true
        root.info = backend.bulbInfo(root.current)
        if (!brightSlider.pressed) brightSlider.value = root.info.bright
        if (!ctSlider.pressed) ctSlider.value = root.info.ct
        if (!powerSwitch.pressed) powerSwitch.checked = root.info.power
        if (typeof delaySwitch !== "undefined" && !delaySwitch.pressed) delaySwitch.checked = (root.info.delayoff || 0) > 0
        if (typeof delaySlider !== "undefined" && !delaySlider.pressed && (root.info.delayoff || 0) > 0) delaySlider.value = root.info.delayoff
        wheel.centerColor = root.info.power ? root.info.hex : "#555566"
        root._syncing = false
    }

    function refreshRooms() {
        if (backend) {
            root.rooms = backend.roomsList
            root.recountOnline()
        }
    }

    function openRoomDialog(name, emoji, hosts) {
        root.editingRoom = name || ""
        roomNameField.text = name || ""
        root.dialogEmoji = emoji || "🚪"
        root.dialogHosts = (hosts || []).slice()
        roomDialog.open()
    }

    function currentRoom() {
        if (root.roomIndex < 0 || root.roomIndex >= root.rooms.length) return null
        return root.rooms[root.roomIndex]
    }

    function refreshSceneTargets() {
        if (!backend) { root.sceneTargets = []; return }
        const targets = []
        for (let i = 0; i < root.rooms.length; i++) {
            const room = root.rooms[i]
            targets.push({type: "room", id: room.id || ("room:" + room.name), label: room.name})
        }
        const n = backend.bulbsModel.rowCount()
        for (let i = 0; i < n; i++) {
            const info = backend.bulbInfo(i)
            targets.push({type: "light", id: info.id || info.host, label: info.name})
        }
        root.sceneTargets = targets
    }

    function targetIndexFor(target) {
        if (!target) return 0
        for (let i = 0; i < root.sceneTargets.length; i++) {
            const candidate = root.sceneTargets[i]
            if (candidate.type === target.type && candidate.id === target.id) return i
        }
        return 0
    }

    function loadSceneDraft() {
        const scene = root.currentScene()
        const previousSceneId = root.sceneDraft.id
        const previousFrames = root.sceneFrames()
        const previousKeyframeIndex = root.sceneKeyframeIndex
        const previousFrameId = previousFrames.length > 0 && previousKeyframeIndex >= 0 && previousKeyframeIndex < previousFrames.length
                ? previousFrames[previousKeyframeIndex].id : ""
        root.sceneSyncing = true
        root.sceneDraft = scene ? JSON.parse(JSON.stringify(scene)) : ({})
        root.refreshSceneTargets()
        root.sceneTargetIndex = root.targetIndexFor(root.sceneDraft.target)
        root.sceneKeyframeIndex = 0
        if (scene && previousSceneId === scene.id) {
            root.sceneKeyframeIndex = previousFrameId
                    ? root.sceneKeyframeIndexById(previousFrameId)
                    : Math.min(previousKeyframeIndex, Math.max(0, root.sceneFrames().length - 1))
        }
        root.syncSceneEditor()
        root.sceneDirty = false
        root.sceneSyncing = false
    }

    function markSceneDirty() {
        // Les objets imbriqués d'un property var n'émettent pas de signal :
        // réassigner le draft pour réévaluer roue, mode couleur et sliders.
        root.sceneDraft = JSON.parse(JSON.stringify(root.sceneDraft))
        root.syncSceneEditor()
        root.sceneDirty = true
    }

    function sceneFrames() {
        return root.sceneDraft.timeline && root.sceneDraft.timeline.keyframes
                ? root.sceneDraft.timeline.keyframes : []
    }

    function sceneKeyframeIndexById(id) {
        const frames = root.sceneFrames()
        for (let i = 0; i < frames.length; i++) {
            if (frames[i].id === id) return i
        }
        return 0
    }

    function ensureSceneTimeline() {
        if (!root.sceneDraft.timeline)
            root.sceneDraft.timeline = {duration: 5000, keyframes: []}
        const timeline = root.sceneDraft.timeline
        if (!timeline.duration) timeline.duration = 5000
        if (!timeline.keyframes) timeline.keyframes = []
        if (!root.sceneDraft.playback)
            root.sceneDraft.playback = {on_manual: "stop", end_mode: "hold", repeat: false}
        if (timeline.keyframes.length === 0 && backend) {
            const base = root.sceneDraft.simple || {on: true, brightness: 100, color: {mode: "rgb", value: "#FFFFFF"}}
            const color = JSON.parse(JSON.stringify(base.color || {mode: "rgb", value: "#FFFFFF"}))
            timeline.keyframes = [
                {id: backend.newKeyframeId(), time: 0, on: base.on !== undefined ? base.on : true,
                 brightness: base.brightness || 100, color: color},
                {id: backend.newKeyframeId(), time: timeline.duration, on: base.on !== undefined ? base.on : true,
                 brightness: base.brightness || 100, color: JSON.parse(JSON.stringify(color))}
            ]
        }
    }

    function syncSceneEditor() {
        let state = null
        if (root.sceneDraft.mode === "timed") {
            const frames = root.sceneFrames()
            if (frames.length > 0) {
                root.sceneKeyframeIndex = Math.max(0, Math.min(root.sceneKeyframeIndex, frames.length - 1))
                state = frames[root.sceneKeyframeIndex]
            } else {
                root.sceneKeyframeIndex = 0
            }
        } else {
            state = root.sceneDraft.simple || null
        }
        root.sceneEditState = state ? JSON.parse(JSON.stringify(state)) : ({})
        const color = state ? state.color : null
        root.sceneWheelColor = color && color.mode === "rgb" ? color.value : "#FFFFFF"
    }

    function updateSceneEdit(field, value) {
        if (!root.sceneDraft.id) return
        if (root.sceneDraft.mode === "timed") {
            const frames = root.sceneFrames()
            if (root.sceneKeyframeIndex < 0 || root.sceneKeyframeIndex >= frames.length) return
            frames[root.sceneKeyframeIndex][field] = value
        } else {
            if (!root.sceneDraft.simple) root.sceneDraft.simple = {}
            root.sceneDraft.simple[field] = value
        }
        root.markSceneDirty()
    }

    function setSceneMode(mode) {
        if (mode !== "simple" && mode !== "timed") return
        if (root.sceneDraft.mode === mode) return
        root.sceneDraft.mode = mode
        root.sceneKeyframeIndex = 0
        if (mode === "timed") root.ensureSceneTimeline()
        root.markSceneDirty()
    }

    function selectSceneKeyframe(index) {
        const frames = root.sceneFrames()
        if (index < 0 || index >= frames.length) return
        root.sceneSyncing = true
        root.sceneKeyframeIndex = index
        root.syncSceneEditor()
        root.sceneSyncing = false
    }

    function addSceneKeyframe() {
        if (root.sceneDraft.mode !== "timed" || !backend) return
        root.ensureSceneTimeline()
        const timeline = root.sceneDraft.timeline
        const frames = timeline.keyframes
        const duration = Number(timeline.duration) || 5000
        const points = [0, duration]
        for (let i = 0; i < frames.length; i++) points.push(Number(frames[i].time) || 0)
        points.sort(function(a, b) { return a - b })
        let bestGap = -1, bestA = 0, bestB = duration
        for (let i = 1; i < points.length; i++) {
            const gap = points[i] - points[i - 1]
            if (gap > bestGap) { bestGap = gap; bestA = points[i - 1]; bestB = points[i] }
        }
        let time = Math.round((bestA + bestB) / 2)
        if (bestGap <= 0) time = Math.min(duration, (frames.length ? Number(frames[frames.length - 1].time) : 0) + 100)
        const base = root.sceneEditState && root.sceneEditState.color
                ? root.sceneEditState : (root.sceneDraft.simple || {})
        const id = backend.newKeyframeId()
        frames.push({id: id, time: time, on: base.on !== undefined ? base.on : true,
                     brightness: base.brightness || 100,
                     color: JSON.parse(JSON.stringify(base.color || {mode: "rgb", value: "#FFFFFF"}))})
        frames.sort(function(a, b) { return a.time - b.time })
        root.sceneKeyframeIndex = root.sceneKeyframeIndexById(id)
        root.markSceneDirty()
    }

    function removeSceneKeyframe() {
        const frames = root.sceneFrames()
        if (frames.length <= 1 || root.sceneKeyframeIndex < 0 || root.sceneKeyframeIndex >= frames.length) return
        frames.splice(root.sceneKeyframeIndex, 1)
        root.sceneKeyframeIndex = Math.min(root.sceneKeyframeIndex, frames.length - 1)
        root.markSceneDirty()
    }

    function setSceneDuration(value) {
        if (!root.sceneDraft.timeline) return
        const timeline = root.sceneDraft.timeline
        const oldDuration = Number(timeline.duration) || 5000
        const duration = Math.max(100, Math.round(Number(value) || oldDuration))
        if (duration === oldDuration) return
        const ratio = duration / oldDuration
        timeline.duration = duration
        const frames = root.sceneFrames()
        for (let i = 0; i < frames.length; i++)
            frames[i].time = Math.max(0, Math.min(duration, Math.round(frames[i].time * ratio)))
        root.markSceneDirty()
    }

    function setSceneEndMode(index) {
        const modes = ["hold", "repeat", "pingpong"]
        if (index < 0 || index >= modes.length) return
        if (!root.sceneDraft.playback) root.sceneDraft.playback = {}
        root.sceneDraft.playback.end_mode = modes[index]
        root.sceneDraft.playback.repeat = modes[index] === "repeat"
        root.markSceneDirty()
    }

    function setSceneKeyframeTime(value) {
        const frames = root.sceneFrames()
        if (root.sceneKeyframeIndex < 0 || root.sceneKeyframeIndex >= frames.length) return
        const id = frames[root.sceneKeyframeIndex].id
        const duration = Number(root.sceneDraft.timeline.duration) || 5000
        frames[root.sceneKeyframeIndex].time = Math.max(0, Math.min(duration, Math.round(Number(value) || 0)))
        frames.sort(function(a, b) { return a.time - b.time })
        root.sceneKeyframeIndex = root.sceneKeyframeIndexById(id)
        root.markSceneDirty()
    }

    function selectScene(index) {
        root.sceneIndex = index
        root.editingSceneName = false
        root.sceneNameError = false
        root.loadSceneDraft()
    }

    function refreshScenes() {
        if (!backend) { root.scenes = []; return }
        root.scenes = backend.scenesList
        if (root.sceneIndex >= root.scenes.length)
            root.sceneIndex = root.scenes.length - 1
        if (root.sceneIndex < 0 && root.scenes.length > 0)
            root.sceneIndex = 0
        root.refreshSceneTargets()
        if (root.sceneManagerMode && root.sceneDraft.id &&
                !root.scenes.some(function(s) { return s.id === root.sceneDraft.id }))
            root.loadSceneDraft()
    }

    function refreshActiveScenes() {
        root.activeSceneIds = backend ? backend.activeSceneIds : []
    }

    function openSceneManager() {
        root.sceneManagerMode = true
        root.settingsMode = true
        root.editingSceneName = false
        root.sceneNameError = false
        root.sceneIndex = -1
        root.sceneDraft = ({})
        root.refreshScenes()
        root.loadSceneDraft()
        root.refreshActiveScenes()
    }

    function closeSceneManager() {
        root.sceneManagerMode = false
        root.settingsMode = false
        root.editingSceneName = false
        root.sceneNameError = false
        root.sceneDraft = ({})
        root.sceneDirty = false
    }

    function createScene() {
        if (!backend) return
        const index = backend.createScene()
        root.refreshScenes()
        if (index >= 0) root.sceneIndex = index
        root.loadSceneDraft()
        root.editingSceneName = false
        root.sceneNameError = false
    }

    function renameCurrentScene(name) {
        const trimmed = (name || "").trim()
        if (!trimmed) {
            root.sceneNameError = true
            return false
        }
        if (!backend || !backend.renameScene(root.sceneIndex, trimmed))
            return false
        root.sceneNameError = false
        root.editingSceneName = false
        root.refreshScenes()
        root.sceneDraft.name = trimmed
        return true
    }

    function saveCurrentScene() {
        if (!backend || !root.sceneDraft.id) return false
        const ok = backend.updateScene(root.sceneDraft.id, root.sceneDraft)
        if (ok) {
            root.sceneDirty = false
            root.refreshScenes()
            root.loadSceneDraft()
        }
        return ok
    }

    function applyCurrentScene() {
        if (!root.saveCurrentScene()) return false
        const ok = backend.applyScene(root.sceneDraft.id)
        root.refreshActiveScenes()
        return ok
    }

    function stopCurrentScene() {
        if (!backend || !root.sceneDraft.id) return false
        const ok = backend.stopScene(root.sceneDraft.id)
        root.refreshActiveScenes()
        return ok
    }

    function sceneIsActive(id) {
        return root.activeSceneIds.indexOf(id) >= 0
    }

    function currentScene() {
        if (root.sceneIndex < 0 || root.sceneIndex >= root.scenes.length) return null
        return root.scenes[root.sceneIndex]
    }

    Connections {
        target: backend ? backend.bulbsModel : null
        function onDataChanged() { root.recountOnline(); root.refreshSceneTargets(); if (root.tab === "rooms") root.updateRoomWheel() }
        function onModelReset() {
            if (backend && root.current >= backend.bulbsModel.rowCount())
                root.current = backend.bulbsModel.rowCount() - 1
            root.recountOnline()
            root.refreshSceneTargets()
        }
        function onRowsRemoved() { root.recountOnline(); root.refreshSceneTargets() }
    }
    Connections {
        target: backend
        function onStatusMessage(m) { root.status = m }
        function onScanFinished() { root.refreshInfo() }
        function onRoomsChanged() { root.refreshRooms(); root.refreshSceneTargets() }
        function onScenesChanged() { root.refreshScenes() }
        function onSceneRuntimeChanged() { root.refreshActiveScenes() }
        function onLanguageChanged() { root.langVersion++ }
        function onProvAps(list) { provDialog.aps = list }
        function onProvLog(s) { provDialog.log += s + "\n" }
        function onProvDone(ok, msg) { provDialog.log += (ok ? "✓ " : "✗ ") + msg + "\n"; provDialog.step = 2; provDialog.resultOk = ok }
        function onProvBusy(b) { provDialog.busy = b }
        function onProvApJoined(ip) { provDialog.lampIp = ip }
        function onProvJoinDone(ok, msg) { if (ok) provDialog.step = 1; else provDialog.log += "✗ " + msg + "\n" }
        function onQuickColorsChanged(list) { root.quickColors = list }
    }

    // envois throttlés pendant les drags
    Timer { id: colorTimer; interval: 120; onTriggered: backend.setColor(root.current, root.pendingHex) }
    Timer { id: brightTimer; interval: 150; onTriggered: backend.setBrightness(root.current, Math.round(brightSlider.value)) }
    Timer { id: ctTimer; interval: 150; onTriggered: backend.setCt(root.current, Math.round(ctSlider.value), Math.round(brightSlider.value)) }
    Timer { id: roomBrightTimer; interval: 150; onTriggered: { const r = root.currentRoom(); if (r) backend.roomSetBrightness(r.name, Math.round(roomBrightSlider.value)) } }
    Timer { id: roomCtTimer; interval: 150; onTriggered: { const r = root.currentRoom(); if (r) backend.roomSetCt(r.name, Math.round(roomCtSlider.value)) } }
    Timer { id: roomColorTimer; interval: 120; onTriggered: { const r = root.currentRoom(); if (r) backend.roomSetColor(r.name, root.pendingRoomHex) } }

    header: Rectangle {
        height: 58
        color: "#1a1d24"
        RowLayout {
            anchors.fill: parent
            anchors.leftMargin: 14
            anchors.rightMargin: 14
            Label { text: "💡 YeeLume"; font.pixelSize: 20; font.bold: true; color: "#f0f0f0" }
            Label {
                text: root.status
                color: "#8fa3bf"
                font.pixelSize: 12
                Layout.fillWidth: true
                elide: Text.ElideRight
            }
            Button { text: "🔄 " + tr("refresh"); onClicked: { backend.discover(); backend.refresh() } }
            Button { text: tr("all_on"); onClicked: backend.allOn() }
            Button { text: tr("all_off"); onClicked: backend.allOff() }
        }
    }

    RowLayout {
        anchors.fill: parent
        anchors.margins: 12
        spacing: 14

        // ---------- sidebar ----------
        Rectangle {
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
                    visible: !root.settingsMode
                    Button {
                        text: tr("tab_bulbs")
                        Layout.fillWidth: true
                        highlighted: root.tab === "bulbs"
                        onClicked: root.tab = "bulbs"
                    }
                    Button {
                        text: tr("tab_rooms")
                        Layout.fillWidth: true
                        highlighted: root.tab === "rooms"
                        onClicked: { root.tab = "rooms"; root.refreshRooms() }
                    }
                }

                // ----- liste des lampes -----
                ListView {
                    id: list
                    Layout.fillWidth: true
                    Layout.fillHeight: true
                    visible: !root.settingsMode && root.tab === "bulbs"
                    clip: true
                    model: root.bulbList
                    currentIndex: root.displayIndexForRow(root.current)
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
                            onClicked: { root.current = del.backendRow; root.refreshInfo() }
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
                                    onClicked: backend.togglePower(del.backendRow)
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
                                        text: root.roomSuffixForHost(host).trim()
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
                        visible: root.bulbList.length === 0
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
                    visible: !root.settingsMode && root.tab === "rooms"
                    clip: true
                    model: root.rooms
                    currentIndex: root.roomIndex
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
                            onClicked: { root.roomIndex = rdel.index; root.updateRoomWheel() }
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
                    visible: !root.settingsMode && root.tab === "rooms"
                    text: tr("new_room")
                    onClicked: root.openRoomDialog("", "🚪", [])
                }

                Button {
                    Layout.fillWidth: true
                    visible: !root.settingsMode && root.tab === "rooms"
                    text: tr("scene_manager")
                    onClicked: root.openSceneManager()
                }

                Button {
                    Layout.fillWidth: true
                    visible: !root.settingsMode && root.tab === "bulbs"
                    text: tr("add_lamp")
                    onClicked: provDialog.open()
                }

                // ----- catégories de settings (colonne de gauche en mode settings) -----
                ListView {
                    id: catList
                    Layout.fillWidth: true
                    Layout.fillHeight: true
                    visible: root.settingsMode && !root.sceneManagerMode
                    clip: true
                    model: root.settingsCategories
                    currentIndex: root.settingsCatIndex
                    delegate: Rectangle {
                        required property int index
                        required property string modelData
                        width: catList.width - 12
                        height: 40
                        radius: 8
                        color: root.settingsCatIndex === index ? "#2b3a55" : (index % 2 ? "#1a1d24" : "#171a21")
                        Label { anchors.centerIn: parent; text: tr(modelData); color: "#eeeeee" }
                        MouseArea { anchors.fill: parent; onClicked: root.settingsCatIndex = index }
                    }
                }

                // ----- liste des scenes (Scene manager) -----
                ListView {
                    id: scenesList
                    Layout.fillWidth: true
                    Layout.fillHeight: true
                    visible: root.sceneManagerMode
                    clip: true
                    model: root.scenes
                    currentIndex: root.sceneIndex
                    delegate: Rectangle {
                        id: sceneDel
                        required property int index
                        required property string id
                        required property string name
                        width: scenesList.width - 12
                        height: 58
                        radius: 8
                        color: root.sceneIndex === index ? "#2b3a55" : (index % 2 ? "#1a1d24" : "#171a21")
                        MouseArea {
                            anchors.fill: parent
                            onClicked: root.selectScene(sceneDel.index)
                        }
                        ColumnLayout {
                            anchors.fill: parent
                            anchors.margins: 8
                            spacing: 2
                            Label {
                                text: (root.sceneIsActive(id) ? "● " : "") + name
                                color: root.sceneIsActive(id) ? "#7ee2a8" : "#eeeeee"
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
                    visible: root.sceneManagerMode
                    text: tr("new_scene")
                    onClicked: root.createScene()
                }

                // ----- bouton settings en bas à gauche -----
                Button {
                    Layout.fillWidth: true
                    text: root.settingsMode ? tr("back") : tr("settings")
                    onClicked: {
                        if (root.sceneManagerMode) root.closeSceneManager()
                        else root.settingsMode = !root.settingsMode
                    }
                }
            }
        }

        // ---------- panneau détail lampe ----------
        Rectangle {
            id: bulbPane
            Layout.fillWidth: true
            Layout.fillHeight: true
            color: "#171a21"
            radius: 10
            visible: !root.settingsMode && root.tab === "bulbs" && root.onlineCount > 0 && root.info.online === true

            ColumnLayout {
                anchors.fill: parent
                anchors.margins: 18
                spacing: 14

                RowLayout {
                    Layout.fillWidth: true
                    ColumnLayout {
                        spacing: 2
                        Layout.fillWidth: true
                        RowLayout {
                            Layout.fillWidth: true
                            spacing: 4
                            Item {
                                id: nameArea
                                height: 30
                                Layout.preferredWidth: Math.min(nameArea.parent.width - 50, Math.max(120, nameLblCard.implicitWidth))
                                Layout.maximumWidth: nameArea.parent.width - 50
                                clip: true
                                Label {
                                    id: nameLblCard
                                    visible: !root.editingName
                                    anchors.left: parent.left
                                    anchors.verticalCenter: parent.verticalCenter
                                    width: Math.min(implicitWidth, parent.width)
                                    text: root.info.name || "—"
                                    font.pixelSize: 24; font.bold: true; color: "#f5f5f5"
                                    elide: Text.ElideRight
                                }
                                TextField {
                                    id: cardNameEditor
                                    visible: root.editingName
                                    anchors.fill: parent
                                    font.pixelSize: 18
                                    onAccepted: {
                                        if (text.trim()) backend.renameBulb(root.current, text.trim())
                                        root.editingName = false
                                    }
                                    Keys.onEscapePressed: root.editingName = false
                                    onActiveFocusChanged: if (!activeFocus) root.editingName = false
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
                                    cardNameEditor.text = root.info.name || ""
                                    root.editingName = true
                                    cardNameEditor.forceActiveFocus()
                                    cardNameEditor.selectAll()
                                }
                            }
                            Item { Layout.fillWidth: true }
                        }
                        Label { text: (root.info.host || "") + " · " + tr("model") + " " + (root.info.model || "?"); color: "#8fa3bf"; font.pixelSize: 12 }
                    }
                    Label { text: root.info.power ? tr("on") : tr("off"); color: root.info.power ? "#7ee2a8" : "#8fa3bf"; font.bold: true }
                    Switch {
                        id: powerSwitch
                        // Anti-reclick ciblé : les autres contrôles restent actifs.
                        enabled: !root.info.pending
                        onToggled: if (!root._syncing) backend.setPower(root.current, checked)
                    }
                }

                RowLayout {
                    Layout.fillWidth: true
                    Layout.fillHeight: true
                    spacing: 24

                    ColorWheel {
                        id: wheel
                        Layout.preferredWidth: Math.min(230, bulbPane.width * 0.4)
                        Layout.preferredHeight: Layout.preferredWidth
                        Layout.alignment: Qt.AlignVCenter
                        onColorPicked: (h, s) => {
                            root.pendingHex = root.hsvToHex(h, s, 1.0)
                            colorTimer.restart()
                        }
                        onReleased: backend.setColor(root.current, root.pendingHex)
                    }

                    ColumnLayout {
                        Layout.fillWidth: true
                        spacing: 18

                        ColumnLayout {
                            Layout.fillWidth: true
                            spacing: 4
                            RowLayout {
                                Layout.fillWidth: true
                                Label { text: tr("brightness"); color: "#c8cfdb" }
                                Item { Layout.fillWidth: true }
                                Label { text: Math.round(brightSlider.value) + " %"; color: "#8fa3bf" }
                            }
                            Slider {
                                id: brightSlider
                                Layout.fillWidth: true
                                from: 1; to: 100; stepSize: 1
                                onMoved: brightTimer.restart()
                                onPressedChanged: if (!pressed) backend.setBrightness(root.current, Math.round(value))
                            }
                        }

                        ColumnLayout {
                            Layout.fillWidth: true
                            spacing: 4
                            // visible aussi pour les strips : le backend émule le CT en RGB
                            RowLayout {
                                Layout.fillWidth: true
                                Label {
                                    text: tr("temp") + (String(root.info.model || "").startsWith("strip") ? " " + tr("temp_emulated") : "")
                                    color: "#c8cfdb"
                                }
                                Item { Layout.fillWidth: true }
                                Label { text: Math.round(ctSlider.value) + " K"; color: "#8fa3bf" }
                            }
                            Slider {
                                id: ctSlider
                                Layout.fillWidth: true
                                from: 1700; to: 6500; stepSize: 50
                                onMoved: ctTimer.restart()
                                onPressedChanged: if (!pressed) backend.setCt(root.current, Math.round(value), Math.round(brightSlider.value))
                            }
                        }

                        // color flow (uniquement si la lampe le supporte)
                        Button {
                            Layout.fillWidth: true
                            visible: root.info.supportsFlow === true
                            text: tr("flow_btn")
                            highlighted: root.info.flowing === 1
                            onClicked: backend.setFlow(root.current, root.info.flowing !== 1)
                        }

                        // extinction auto avec timer (set_delayoff)
                        RowLayout {
                            Layout.fillWidth: true
                            visible: root.info.supportsDelayoff === true
                            spacing: 10
                            Switch {
                                id: delaySwitch
                                onToggled: if (!root._syncing) backend.setDelayoff(root.current, checked ? Math.round(delaySlider.value) : 0)
                            }
                            Label { text: tr("auto_off"); color: "#c8cfdb" }
                            Slider {
                                id: delaySlider
                                Layout.fillWidth: true
                                from: 5; to: 240; stepSize: 5; value: 30
                                enabled: delaySwitch.checked
                                onPressedChanged: if (!pressed && delaySwitch.checked) backend.setDelayoff(root.current, Math.round(value))
                            }
                            Label { text: Math.round(delaySlider.value) + " " + tr("minutes"); color: "#8fa3bf" }
                        }

                        Item { Layout.fillHeight: true }

                        Item { Layout.fillHeight: true }
                    }
                }
            }
        }

        // ---------- panneau détail room ----------
        Rectangle {
            id: roomPane
            Layout.fillWidth: true
            Layout.fillHeight: true
            color: "#171a21"
            radius: 10
            clip: true                      // le contenu ne dépasse jamais du cadre gris
            visible: !root.settingsMode && root.tab === "rooms" && root.roomIndex >= 0 && root.currentRoom() !== null

            property var room: root.currentRoom()

            ScrollView {
                id: roomScroll
                anchors.fill: parent
                anchors.margins: 18
                clip: true
                contentWidth: availableWidth

                ColumnLayout {
                    width: roomScroll.availableWidth
                    spacing: 16

                    RowLayout {
                        Layout.fillWidth: true
                        Label { text: ((roomPane.room && roomPane.room.emoji) || "🚪") + " " + (roomPane.room ? roomPane.room.name : ""); font.pixelSize: 24; font.bold: true; color: "#f5f5f5"; elide: Text.ElideRight; Layout.fillWidth: true }
                        Label { text: (roomPane.room ? roomPane.room.count : 0) + " " + tr("bulbs_unit"); color: "#8fa3bf" }
                        Button { text: tr("edit"); onClicked: root.openRoomDialog(roomPane.room.name, roomPane.room.emoji, roomPane.room.bulbs) }
                        Button {
                            id: roomDelBtn
                            text: tr("delete")
                            ToolTip.text: tr("del_room_tip")
                            ToolTip.visible: hovered
                            onClicked: roomDelDialog.open()
                            // même style que le bouton edit, mais en rouge
                            background: Rectangle { radius: 6; color: "#2a1a1e"; border.color: "#e06060"; border.width: 1 }
                            contentItem: Label { text: roomDelBtn.text; color: "#e06060"; horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter }
                        }
                    }

                    RowLayout {
                        Layout.fillWidth: true
                        spacing: 10
                        Button { text: tr("room_on"); onClicked: backend.roomSetPower(roomPane.room.name, true) }
                        Button { text: tr("room_off"); onClicked: backend.roomSetPower(roomPane.room.name, false) }
                    }

                    RowLayout {
                        Layout.fillWidth: true
                        spacing: 24

                        ColorWheel {
                            id: roomWheel
                            Layout.preferredWidth: Math.min(230, roomPane.width * 0.4 - 36)
                            Layout.preferredHeight: Layout.preferredWidth
                            Layout.alignment: Qt.AlignVCenter
                            centerColor: root.roomWheelColor
                            onColorPicked: (h, s) => {
                                root.pendingRoomHex = root.hsvToHex(h, s, 1.0)
                                root.roomWheelColor = root.pendingRoomHex
                                roomColorTimer.restart()
                            }
                            onReleased: { const r = root.currentRoom(); if (r) backend.roomSetColor(r.name, root.pendingRoomHex) }
                        }

                        ColumnLayout {
                            Layout.fillWidth: true
                            spacing: 18

                            ColumnLayout {
                                Layout.fillWidth: true
                                spacing: 4
                                RowLayout {
                                    Layout.fillWidth: true
                                    Label { text: tr("brightness_room"); color: "#c8cfdb" }
                                    Item { Layout.fillWidth: true }
                                    Label { text: Math.round(roomBrightSlider.value) + " %"; color: "#8fa3bf" }
                                }
                                Slider {
                                    id: roomBrightSlider
                                    Layout.fillWidth: true
                                    from: 1; to: 100; value: 100
                                    onMoved: roomBrightTimer.restart()
                                    onPressedChanged: if (!pressed && roomPane.room) backend.roomSetBrightness(roomPane.room.name, Math.round(value))
                                }
                            }

                            ColumnLayout {
                                Layout.fillWidth: true
                                spacing: 4
                                RowLayout {
                                    Layout.fillWidth: true
                                    Label { text: tr("temp_room"); color: "#c8cfdb" }
                                    Item { Layout.fillWidth: true }
                                    Label { text: Math.round(roomCtSlider.value) + " K"; color: "#8fa3bf" }
                                }
                                Slider {
                                    id: roomCtSlider
                                    Layout.fillWidth: true
                                    from: 1700; to: 6500; stepSize: 50; value: 4000
                                    onMoved: roomCtTimer.restart()
                                    onPressedChanged: if (!pressed && roomPane.room) backend.roomSetCt(roomPane.room.name, Math.round(value))
                                }
                            }

                            ColumnLayout {
                                Layout.fillWidth: true
                                spacing: 6
                                Label { text: tr("quick_colors"); color: "#c8cfdb" }
                                Flow {
                                    Layout.fillWidth: true
                                    spacing: 8
                                    // cercle + : ajoute la couleur actuellement sélectionnée
                                    Rectangle {
                                        width: 34; height: 34; radius: 17
                                        color: "transparent"
                                        border.color: "#8fa3bf"; border.width: 2
                                        Label { anchors.centerIn: parent; text: "+"; color: "#8fa3bf"; font.pixelSize: 18; font.bold: true }
                                        MouseArea { anchors.fill: parent; onClicked: backend.addQuickColor(root.roomWheelColor || "#FFFFFF") }
                                    }
                                    Repeater {
                                        model: root.quickColors
                                        delegate: Rectangle {
                                            required property string modelData
                                            width: 34; height: 34; radius: 17
                                            color: modelData
                                            border.color: "#00000088"
                                            MouseArea {
                                                anchors.fill: parent
                                                onClicked: {
                                                    if (roomPane.room) {
                                                        backend.roomSetColor(roomPane.room.name, modelData)
                                                        root.pendingRoomHex = modelData
                                                        root.roomWheelColor = modelData
                                                    }
                                                }
                                            }
                                        }
                                    }
                                    // cercle ✕ rouge : supprime la dernière quick color (dès la 1ʳᵉ)
                                    Rectangle {
                                        width: 34; height: 34; radius: 17
                                        visible: root.quickColors.length > 0
                                        color: "#e06060"
                                        Label { anchors.centerIn: parent; text: "✕"; color: "#ffffff"; font.pixelSize: 15; font.bold: true }
                                        MouseArea { anchors.fill: parent; onClicked: backend.removeLastQuickColor() }
                                    }
                                }
                            }
                        }
                    }

                    Label {
                        Layout.fillWidth: true
                        wrapMode: Text.WordWrap
                        color: "#8fa3bf"; font.pixelSize: 12
                        // noms des lampes (pas les IPs)
                        text: roomPane.room ? roomPane.room.bulbs.map(function(h) {
                            const r = backend.rowOfHost(h)
                            return r >= 0 ? backend.bulbInfo(r).name : h
                        }).join(", ") : ""
                    }
                }
            }
        }

        // ---------- panneau d'édition d'une scene ----------
        Rectangle {
            id: scenePane
            Layout.fillWidth: true
            Layout.fillHeight: true
            color: "#171a21"
            radius: 10
            visible: root.sceneManagerMode
            property var scene: root.sceneIndex >= 0 && root.sceneIndex < root.scenes.length
                                ? root.scenes[root.sceneIndex] : null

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
                                visible: !root.editingSceneName
                                anchors.left: parent.left
                                anchors.verticalCenter: parent.verticalCenter
                                width: Math.min(implicitWidth, parent.width)
                                text: scenePane.scene ? scenePane.scene.name : ""
                                font.pixelSize: 24; font.bold: true; color: "#f5f5f5"
                                elide: Text.ElideRight
                            }
                            TextField {
                                id: sceneNameEditor
                                visible: root.editingSceneName
                                anchors.fill: parent
                                font.pixelSize: 18
                                onTextChanged: root.sceneNameError = false
                                onAccepted: root.renameCurrentScene(text)
                                Keys.onEscapePressed: {
                                    root.editingSceneName = false
                                    root.sceneNameError = false
                                }
                                onActiveFocusChanged: {
                                    if (!activeFocus) {
                                        root.editingSceneName = false
                                        root.sceneNameError = false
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
                                    root.editingSceneName = true
                                    root.sceneNameError = false
                                    sceneNameEditor.forceActiveFocus()
                                    sceneNameEditor.selectAll()
                                }
                            }
                        }
                        Item { Layout.fillWidth: true }
                    }

                    Label {
                        visible: root.sceneNameError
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
                            model: root.sceneTargets
                            textRole: "label"
                            currentIndex: root.sceneTargetIndex
                            onActivated: {
                                if (!root.sceneSyncing && index >= 0 && index < root.sceneTargets.length) {
                                    const target = root.sceneTargets[index]
                                    root.sceneDraft.target = {type: target.type, id: target.id}
                                    root.sceneTargetIndex = index
                                    root.markSceneDirty()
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
                            model: [tr("mode_simple"), tr("mode_timed")]
                            currentIndex: root.sceneDraft.mode === "timed" ? 1 : 0
                            onActivated: {
                                if (!root.sceneSyncing)
                                    root.setSceneMode(index === 1 ? "timed" : "simple")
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
                            text: root.sceneIsActive(root.sceneDraft.id) ? "● " + tr("scene_active") : ""
                            color: "#7ee2a8"
                            font.pixelSize: 12
                        }
                        Item { Layout.fillWidth: true }
                    }

                    ColumnLayout {
                        Layout.fillWidth: true
                        spacing: 10
                        visible: root.sceneDraft.mode === "timed"

                        RowLayout {
                            Layout.fillWidth: true
                            spacing: 8
                            Label { text: tr("timeline_duration"); color: "#c8cfdb" }
                            SpinBox {
                                id: sceneDurationSpin
                                from: 100; to: 3600000; stepSize: 100
                                value: root.sceneDraft.timeline ? root.sceneDraft.timeline.duration : 5000
                                onValueModified: root.setSceneDuration(value)
                            }
                            Label { text: "ms"; color: "#8fa3bf" }
                            Item { Layout.fillWidth: true }
                            Label { text: tr("timeline_end"); color: "#c8cfdb" }
                            ComboBox {
                                id: sceneEndModeCombo
                                model: [tr("end_hold"), tr("end_repeat"), tr("end_pingpong")]
                                currentIndex: root.sceneDraft.playback && root.sceneDraft.playback.end_mode === "repeat" ? 1 :
                                              (root.sceneDraft.playback && root.sceneDraft.playback.end_mode === "pingpong" ? 2 : 0)
                                onActivated: if (!root.sceneSyncing) root.setSceneEndMode(index)
                            }
                        }

                        RowLayout {
                            Layout.fillWidth: true
                            Label { text: tr("keyframes"); color: "#c8cfdb" }
                            Item { Layout.fillWidth: true }
                            Button {
                                text: scenePane.width < 560 ? "＋" : tr("add_keyframe")
                                ToolTip.text: tr("add_keyframe")
                                ToolTip.visible: hovered
                                onClicked: root.addSceneKeyframe()
                            }
                            Button {
                                text: scenePane.width < 560 ? "−" : tr("remove_keyframe")
                                ToolTip.text: tr("remove_keyframe")
                                ToolTip.visible: hovered
                                enabled: root.sceneFrames().length > 1
                                onClicked: root.removeSceneKeyframe()
                            }
                        }

                        Rectangle {
                            id: sceneTimelineTrack
                            Layout.fillWidth: true
                            Layout.preferredHeight: 58
                            color: "#10131a"
                            radius: 6
                            clip: true
                            Rectangle {
                                anchors.left: parent.left
                                anchors.right: parent.right
                                anchors.verticalCenter: parent.verticalCenter
                                anchors.margins: 12
                                height: 2
                                color: "#3b4252"
                            }
                            Repeater {
                                model: root.sceneFrames()
                                delegate: Rectangle {
                                    required property var modelData
                                    required property int index
                                    width: 14; height: 14; radius: 7
                                    x: Math.max(0, Math.min(sceneTimelineTrack.width - width - 12,
                                          12 + (Number(modelData.time) || 0) / Math.max(1, Number(root.sceneDraft.timeline ? root.sceneDraft.timeline.duration : 5000) || 5000) * (sceneTimelineTrack.width - 24 - width)))
                                    y: (sceneTimelineTrack.height - height) / 2 - 7
                                    color: root.sceneKeyframeIndex === index ? "#FFE135" :
                                           (modelData.color && modelData.color.mode === "rgb" ? modelData.color.value : "#F4D35E")
                                    border.color: root.sceneKeyframeIndex === index ? "#FFFFFF" : "#0A0C10"
                                    border.width: 2
                                    MouseArea { anchors.fill: parent; onClicked: root.selectSceneKeyframe(index) }
                                }
                            }
                            Label {
                                anchors.left: parent.left; anchors.bottom: parent.bottom
                                anchors.margins: 5
                                width: Math.min(implicitWidth, parent.width * 0.25)
                                text: "0 ms"; color: "#667085"; font.pixelSize: 10
                                elide: Text.ElideRight
                            }
                            Label {
                                anchors.right: parent.right; anchors.bottom: parent.bottom
                                anchors.margins: 5
                                width: Math.min(implicitWidth, parent.width * 0.35)
                                text: (root.sceneDraft.timeline ? root.sceneDraft.timeline.duration : 5000) + " ms"
                                color: "#667085"; font.pixelSize: 10
                                elide: Text.ElideRight
                                horizontalAlignment: Text.AlignRight
                            }
                        }

                        RowLayout {
                            Layout.fillWidth: true
                            spacing: 8
                            Label {
                                text: scenePane.width < 560 ? "#" + (root.sceneKeyframeIndex + 1) :
                                      tr("keyframe_selected") + " " + (root.sceneKeyframeIndex + 1)
                                color: "#c8cfdb"
                            }
                            Item { Layout.fillWidth: true }
                            Label {
                                text: tr("keyframe_time")
                                visible: scenePane.width >= 560
                                color: "#c8cfdb"
                            }
                            SpinBox {
                                id: sceneKeyframeTimeSpin
                                from: 0
                                to: root.sceneDraft.timeline ? root.sceneDraft.timeline.duration : 5000
                                stepSize: 100
                                value: root.sceneEditState.time !== undefined ? root.sceneEditState.time : 0
                                onValueModified: root.setSceneKeyframeTime(value)
                            }
                            Label { text: "ms"; color: "#8fa3bf" }
                        }

                        Repeater {
                            model: root.sceneFrames()
                            delegate: Rectangle {
                                required property var modelData
                                required property int index
                                Layout.fillWidth: true
                                Layout.preferredHeight: 30
                                radius: 5
                                clip: true
                                color: root.sceneKeyframeIndex === index ? "#2b3a55" : "#1a1d24"
                                RowLayout {
                                    anchors.fill: parent
                                    anchors.margins: 7
                                    spacing: 8
                                    clip: true
                                    Rectangle {
                                        width: 12; height: 12; radius: 6
                                        color: modelData.color && modelData.color.mode === "rgb" ? modelData.color.value : "#F4D35E"
                                    }
                                    Label {
                                        text: "#" + (index + 1) + " · " + (Number(modelData.time) || 0) + " ms"
                                        color: "#eeeeee"
                                        Layout.fillWidth: true
                                        Layout.minimumWidth: 0
                                        elide: Text.ElideRight
                                    }
                                    Label {
                                        text: (Number(modelData.brightness) || 0) + " %"
                                        color: "#8fa3bf"
                                        Layout.preferredWidth: 42
                                        Layout.maximumWidth: 42
                                        elide: Text.ElideRight
                                    }
                                }
                                MouseArea { anchors.fill: parent; onClicked: root.selectSceneKeyframe(index) }
                            }
                        }
                    }

                    ColumnLayout {
                        Layout.fillWidth: true
                        spacing: 10
                        visible: root.sceneDraft.mode !== "timed" || root.sceneFrames().length > 0

                        RowLayout {
                            Layout.fillWidth: true
                            Label { text: tr("scene_power"); color: "#c8cfdb" }
                            Item { Layout.fillWidth: true }
                            Switch {
                                id: scenePowerSwitch
                                checked: root.sceneEditState.on !== undefined ? root.sceneEditState.on : true
                                onToggled: {
                                    if (!root.sceneSyncing)
                                        root.updateSceneEdit("on", checked)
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
                                value: root.sceneEditState.brightness !== undefined ? root.sceneEditState.brightness : 100
                                onMoved: {
                                    if (!root.sceneSyncing)
                                        root.updateSceneEdit("brightness", Math.round(value))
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
                                currentIndex: root.sceneEditState.color && root.sceneEditState.color.mode === "ct" ? 1 : 0
                                onActivated: {
                                    if (!root.sceneSyncing) {
                                        root.updateSceneEdit("color", index === 1
                                                ? {mode: "ct", value: 4000}
                                                : {mode: "rgb", value: root.sceneWheelColor})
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
                            visible: !!root.sceneEditState.color && root.sceneEditState.color.mode !== "ct"
                            centerColor: root.sceneWheelColor
                            onColorPicked: (h, s) => {
                                if (root.sceneSyncing) return
                                const hex = root.hsvToHex(h, s, 1.0)
                                root.sceneWheelColor = hex
                                root.updateSceneEdit("color", {mode: "rgb", value: hex})
                            }
                        }

                        ColumnLayout {
                            Layout.fillWidth: true
                            spacing: 4
                            visible: !!root.sceneEditState.color && root.sceneEditState.color.mode === "ct"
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
                                value: root.sceneEditState.color && root.sceneEditState.color.mode === "ct" ? root.sceneEditState.color.value : 4000
                                onMoved: {
                                    if (!root.sceneSyncing)
                                        root.updateSceneEdit("color", {mode: "ct", value: Math.round(value)})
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
                    enabled: root.sceneDirty
                    onClicked: root.saveCurrentScene()
                }
                Button {
                    text: tr("scene_apply")
                    highlighted: true
                    onClicked: root.applyCurrentScene()
                }
                Button {
                    text: tr("scene_stop")
                    visible: root.sceneIsActive(root.sceneDraft.id)
                    onClicked: root.stopCurrentScene()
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

        // ---------- panneau settings ----------
        Rectangle {
            id: settingsPane
            Layout.fillWidth: true
            Layout.fillHeight: true
            color: "#171a21"
            radius: 10
            visible: root.settingsMode && !root.sceneManagerMode

            ColumnLayout {
                anchors.fill: parent
                anchors.margins: 18
                spacing: 16

                Label { text: tr("settings"); font.pixelSize: 24; font.bold: true; color: "#f5f5f5" }
                Label { text: tr(root.settingsCategories[root.settingsCatIndex] || "general"); font.pixelSize: 16; color: "#c8cfdb" }

                // ---- catégorie Général ----
                RowLayout {
                    Layout.fillWidth: true
                    spacing: 12
                    visible: root.settingsCatIndex === 0
                    Label { text: tr("language"); color: "#c8cfdb" }
                    ComboBox {
                        id: langCombo
                        model: ["Français", "English"]
                        currentIndex: backend ? (backend.lang === "fr" ? 0 : 1) : 1
                        onActivated: backend.setLanguage(currentIndex === 0 ? "fr" : "en")
                    }
                    Item { Layout.fillWidth: true }
                }

                // ---- catégorie Advanced ----
                ColumnLayout {
                    Layout.fillWidth: true
                    spacing: 14
                    visible: root.settingsCatIndex === 1

                    RowLayout {
                        Layout.fillWidth: true
                        spacing: 12
                        Label { text: tr("effect"); color: "#c8cfdb" }
                        ComboBox {
                            id: effectCombo
                            objectName: "effectCombo"
                            model: [tr("effect_smooth"), tr("effect_sudden")]
                            currentIndex: backend && backend.effect === "sudden" ? 1 : 0
                            onActivated: (index) => {
                                if (backend) backend.setEffect(index === 1 ? "sudden" : "smooth")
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
                            value: backend ? backend.duration : 400
                            onMoved: if (!pressed && backend) backend.setDuration(Math.round(value))
                            onPressedChanged: if (!pressed && backend) backend.setDuration(Math.round(value))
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

                // ---- catégorie À propos ----
                ColumnLayout {
                    Layout.fillWidth: true
                    spacing: 10
                    visible: root.settingsCatIndex === 2
                    Image {
                        source: appIcon
                        Layout.preferredWidth: 64
                        Layout.preferredHeight: 64
                        fillMode: Image.PreserveAspectFit
                    }
                    Label { text: "YeeLume"; font.pixelSize: 22; font.bold: true; color: "#f5f5f5" }
                    Label { text: tr("made_by"); color: "#c8cfdb"; font.pixelSize: 14 }
                    Label {
                        text: '<a href="https://github.com/Valentin-Anfossi/YeeLume" style="color:#7aa2f7; text-decoration:none">github.com/Valentin-Anfossi/YeeLume</a>'
                        onLinkActivated: (link) => Qt.openUrlExternally(link)
                        font.pixelSize: 13
                    }
                    Item { Layout.fillHeight: true }
                }

                Item { Layout.fillHeight: true }
            }
        }
    }

    // ---------- wizard provisioning (lampe reset), en 3 étapes ----------
    Dialog {
        id: provDialog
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
                        onClicked: backend.scanAps()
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
                    onClicked: backend.joinAp(provDialog.aps[provDialog.sel])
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
                        onClicked: backend.runOnboard(provSsid.text.trim(), provPsk.text)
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

    // ---------- confirmation suppression de room ----------
    Dialog {
        id: roomDelDialog
        modal: true
        title: tr("del_room_title").replace("{n}", roomPane.room ? roomPane.room.name : "")
        standardButtons: Dialog.Ok | Dialog.Cancel
        width: 400
        anchors.centerIn: parent
        Label {
            width: parent.width
            wrapMode: Text.WordWrap
            color: "#c8cfdb"
            text: tr("del_room_msg").replace("{n}", roomPane.room ? roomPane.room.name : "")
        }
        onAccepted: if (roomPane.room) backend.deleteRoom(roomPane.room.name)
    }

    // ---------- dialog création / édition de room ----------
    Dialog {
        id: roomDialog
        modal: true
        title: root.editingRoom === "" ? tr("new_room_title") : tr("edit_room_title").replace("{n}", root.editingRoom)
        width: 380
        anchors.centerIn: parent
        // boutons custom : on garde le dialog ouvert si le nom est vide
        footer: RowLayout {
            spacing: 8
            Item { Layout.fillWidth: true }
            Button {
                text: tr("cancel")
                onClicked: roomDialog.close()
            }
            Button {
                text: tr("ok")
                highlighted: true
                onClicked: {
                    const name = roomNameField.text.trim()
                    if (name) {
                        roomNameError.visible = false
                        backend.updateRoom(root.editingRoom, name, root.dialogEmoji, root.dialogHosts)
                        roomDialog.close()
                    } else {
                        roomNameError.visible = true   // garde-fou : pas de room sans nom
                    }
                }
            }
        }

        ColumnLayout {
            width: parent.width
            spacing: 10
            TextField {
                id: roomNameField
                Layout.fillWidth: true
                placeholderText: tr("room_name_ph")
                onTextChanged: roomNameError.visible = false
            }
            Label {
                id: roomNameError
                visible: false
                Layout.fillWidth: true
                wrapMode: Text.WordWrap
                color: "#e06060"
                font.pixelSize: 12
                text: tr("room_name_required")
            }
            Label { text: tr("emoji_label"); color: "#c8cfdb" }
            Flow {
                Layout.fillWidth: true
                spacing: 6
                Repeater {
                    model: root.roomEmojis
                    delegate: Button {
                        required property string modelData
                        text: modelData
                        flat: true
                        highlighted: root.dialogEmoji === modelData
                        font.pixelSize: 18
                        implicitWidth: 40
                        implicitHeight: 36
                        onClicked: root.dialogEmoji = modelData
                    }
                }
            }
            Label { text: tr("bulbs_in_room"); color: "#c8cfdb" }
            ScrollView {
                Layout.fillWidth: true
                Layout.preferredHeight: 220
                clip: true
                ColumnLayout {
                    width: roomDialog.availableWidth
                    spacing: 4
                    Repeater {
                        model: backend ? backend.bulbsModel : null
                        delegate: CheckBox {
                            required property string host
                            required property string name
                            text: name + "  (" + host + ")"
                            checked: root.dialogHosts.indexOf(host) >= 0
                            onToggled: {
                                let arr = root.dialogHosts.slice()
                                const i = arr.indexOf(host)
                                if (checked && i < 0) arr.push(host)
                                if (!checked && i >= 0) arr.splice(i, 1)
                                root.dialogHosts = arr
                            }
                        }
                    }
                }
            }
        }

    }

    Component.onCompleted: { root.refreshRooms(); root.refreshScenes(); if (backend) root.quickColors = backend.quickColors() }
}
