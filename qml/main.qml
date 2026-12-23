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
    property string lightRgbHex: "#FFFFFF"  // dernier RGB, même quand le CT est affiché
    property string lightMode: "ct"         // "ct" par défaut | "rgb"
    property int _infoRow: -1
    property bool _colorEditing: false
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
                label: info.name + " · " + info.host,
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
        if (root.diagnosticRow < 0 || root.diagnosticRow >= n)
            root.diagnosticRow = root.bulbList.length ? root.bulbList[0].backendRow : -1
        // Si la sélection courante est offline, prendre la première lampe de la
        // vue triée (et non la première ligne du modèle backend).
        const first = online.length ? online[0].backendRow : -1
        if (root.onlineCount > 0 && root.current >= 0 && root.current < n && !backend.bulbInfo(root.current).online)
            root.current = first
        root.refreshInfo()
    }

    // tr(key): binding dépend de langVersion pour se réévaluer au changement de langue
    function tr(key) { return (root.langVersion, backend ? backend.t(key) : key) }

    function applyDiagnosticPreset(index) {
        if (index < 0 || index >= root.diagnosticPresets.length) return
        const preset = root.diagnosticPresets[index]
        root.diagnosticCommandIndex = index
        root.diagnosticMethod = preset.method
        root.diagnosticParamsText = JSON.stringify(preset.params)
    }

    function diagnosticJson(value) {
        if (value === undefined || value === null) return ""
        if (typeof value === "string") return value
        try { return JSON.stringify(value) } catch (e) { return String(value) }
    }

    function addDiagnosticLog(event) {
        const item = Object.assign({}, event)
        if (!item.timestamp) item.timestamp = new Date().getTime() / 1000
        const logs = root.diagnosticLogs.slice()
        logs.push(item)
        if (logs.length > 300) logs.splice(0, logs.length - 300)
        root.diagnosticLogs = logs
    }

    function diagnosticTime(seconds) {
        const date = new Date(seconds * 1000)
        const pad = (value) => String(value).padStart(2, "0")
        return pad(date.getHours()) + ":" + pad(date.getMinutes()) + ":" + pad(date.getSeconds())
    }

    function formatDiagnosticLog(event) {
        const stamp = event.timestamp ? diagnosticTime(event.timestamp) : ""
        const direction = event.direction || "local"
        if (direction === "out" || direction === "in") {
            const arrow = direction === "out" ? "→ YeeLume → lampe" : "← lampe → YeeLume"
            const payload = event.payload !== undefined ? event.payload
                    : {method: event.method, params: event.params}
            return stamp + " " + arrow + " " + diagnosticJson(payload)
        }
        if (direction === "error")
            return stamp + " ✗ " + (event.method || "diagnostic") + " " + diagnosticJson(event.error)
        if (direction === "done")
            return stamp + (event.ok ? " ✓ " : " ✗ ") + (event.method || "diagnostic") +
                    (event.error ? " " + diagnosticJson(event.error) : "")
        let text = stamp + " • " + (event.message || event.method || "local")
        if (event.capabilities) text += "\n" + diagnosticJson(event.capabilities)
        if (event.params !== undefined) text += "\nparams: " + diagnosticJson(event.params)
        return text
    }

    function diagnosticLogColor(event) {
        if (event.direction === "out") return "#7aa2f7"
        if (event.direction === "in") return "#7ee2a8"
        if (event.direction === "error") return "#e06060"
        if (event.direction === "done") return event.ok ? "#7ee2a8" : "#e06060"
        return "#e0a060"
    }

    function runDiagnostic() {
        if (!backend || root.diagnosticBusy || root.diagnosticRow < 0) return false
        let params
        try {
            params = JSON.parse(root.diagnosticParamsText)
            if (!Array.isArray(params)) throw new Error("Les params doivent être un tableau JSON")
        } catch (e) {
            root.addDiagnosticLog({direction: "error", method: root.diagnosticMethod,
                                   error: String(e)})
            return false
        }
        const ok = backend.runDiagnostic(root.diagnosticRow, root.diagnosticMethod, params)
        if (ok) root.diagnosticBusy = true
        return ok
    }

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
    property var settingsCategories: ["general", "advanced", "diagnostic", "about"]
    property int settingsCatIndex: 0

    // Diagnostic lampe : presets + méthode/params JSON librement éditables.
    property int diagnosticRow: -1
    property int diagnosticCommandIndex: 0
    property string diagnosticMethod: "get_prop"
    property string diagnosticParamsText: '["power", "bright", "color_mode", "ct", "rgb", "model", "fw_ver", "flowing", "support"]'
    property var diagnosticLogs: []
    property bool diagnosticBusy: false
    property var diagnosticPresets: [
        {label: "get_prop", method: "get_prop", params: ["power", "bright", "color_mode", "ct", "rgb", "model", "fw_ver", "flowing", "support"]},
        {label: "set_power ON", method: "set_power", params: ["on", "smooth", 400]},
        {label: "set_power OFF", method: "set_power", params: ["off", "smooth", 400]},
        {label: "toggle", method: "toggle", params: []},
        {label: "set_bright 80%", method: "set_bright", params: [80, "smooth", 400]},
        {label: "set_rgb rouge", method: "set_rgb", params: [16711680, "smooth", 400]},
        {label: "set_ct_abx 4000K", method: "set_ct_abx", params: [4000, "smooth", 400]},
        {label: "set_scene color", method: "set_scene", params: ["color", 16711680, 80]},
        {label: "set_scene ct", method: "set_scene", params: ["ct", 4000, 80]},
        {label: "set_scene cf RGB", method: "set_scene", params: ["cf", 1, 1, "400, 1, 16711680, 80"]},
        {label: "set_scene cf CT", method: "set_scene", params: ["cf", 1, 1, "400, 2, 4000, 80"]},
        {label: "set_scene cf OFF", method: "set_scene", params: ["cf", 1, 2, "400, 1, 16711680, 80"]},
        {label: "start_cf", method: "start_cf", params: [1, 1, "400, 1, 16711680, 80"]},
        {label: "stop_cf", method: "stop_cf", params: []}
    ]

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
    property var sceneEditState: ({})   // valeurs du Preset (copie de travail)
    property var sceneOpenSteps: ({})   // id de step -> dépliée ou non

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

    function updateLightWheel() {
        if (typeof bulbPane.wheelControl === "undefined") return
        bulbPane.wheelControl.centerColor = root.info.power
                ? (root.lightMode === "ct" ? root.info.hex : root.pendingHex)
                : "#555566"
    }

    function sendLightState() {
        return root.sendLightStateWithPower(false)
    }

    function sendLightStateWithPower(powerChange) {
        if (!backend || root._syncing || root.current < 0 ||
                root.current >= backend.bulbsModel.rowCount()) return false
        const value = root.lightMode === "ct"
                ? Math.round(bulbPane.ctControl.value)
                : parseInt(root.pendingHex.replace("#", ""), 16)
        if (!isFinite(value)) return false
        return backend.setLightState(root.current, bulbPane.powerControl.checked,
                                     Math.round(bulbPane.brightnessControl.value),
                                     root.lightMode, value, powerChange === true)
    }

    function setLightMode(mode) {
        if (mode !== "ct" && mode !== "rgb") return
        const changed = root.lightMode !== mode
        root.lightMode = mode
        if (mode === "rgb") root.pendingHex = root.lightRgbHex
        root.updateLightWheel()
        // Le toggle applique aussi le mode choisi ; les prochains sliders
        // réutiliseront exactement ce mode et les deux valeurs affichées.
        if (changed) root.sendLightState()
    }

    function refreshInfo() {
        if (!backend || root.current < 0 || root.current >= backend.bulbsModel.rowCount()) return
        const rowChanged = root._infoRow !== root.current
        root._infoRow = root.current
        root._syncing = true
        root.info = backend.bulbInfo(root.current)
        // Une nouvelle card repart en température. Pendant un drag couleur, ne
        // jamais remplacer pendingHex par une ancienne notification de la lampe.
        if (rowChanged) root.lightMode = "ct"
        if (rowChanged || (!root._colorEditing && !bulbPane.colorTimerControl.running)) {
            root.lightRgbHex = root.info.rgbHex || root.info.hex || "#FFFFFF"
            root.pendingHex = root.lightRgbHex
        }
        if (!bulbPane.brightnessControl.pressed) bulbPane.brightnessControl.value = root.info.bright
        if (!bulbPane.ctControl.pressed) bulbPane.ctControl.value = root.info.ct
        if (!bulbPane.powerControl.pressed) bulbPane.powerControl.checked = root.info.power
        if (typeof bulbPane.delaySwitchControl !== "undefined" && !bulbPane.delaySwitchControl.pressed) bulbPane.delaySwitchControl.checked = (root.info.delayoff || 0) > 0
        if (typeof bulbPane.delaySliderControl !== "undefined" && !bulbPane.delaySliderControl.pressed && (root.info.delayoff || 0) > 0) bulbPane.delaySliderControl.value = root.info.delayoff
        root.updateLightWheel()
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
        roomDialog.setName(name || "")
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
        const previousOpen = root.sceneOpenSteps || ({})
        root.sceneSyncing = true
        root.sceneDraft = scene ? JSON.parse(JSON.stringify(scene)) : ({})
        root.refreshSceneTargets()
        root.sceneTargetIndex = root.targetIndexFor(root.sceneDraft.target)
        const open = {}
        const steps = root.sceneDraft.steps || []
        for (let i = 0; i < steps.length; i++) {
            if (previousOpen[steps[i].id]) open[steps[i].id] = true
        }
        root.sceneOpenSteps = open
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

    function sceneSteps() {
        return root.sceneDraft.steps || []
    }

    function syncSceneEditor() {
        const state = root.sceneDraft.mode === "preset" ? root.sceneDraft.preset : null
        root.sceneEditState = state ? JSON.parse(JSON.stringify(state)) : ({})
        const color = state ? state.color : null
        root.sceneWheelColor = color && color.mode === "rgb" ? color.value : "#FFFFFF"
    }

    function updateSceneEdit(field, value) {
        if (!root.sceneDraft.id || root.sceneDraft.mode !== "preset") return
        if (!root.sceneDraft.preset) root.sceneDraft.preset = {}
        root.sceneDraft.preset[field] = value
        root.markSceneDirty()
    }

    function setSceneMode(mode) {
        if (mode !== "preset" && mode !== "timed") return
        if (root.sceneDraft.mode === mode) return
        root.sceneDraft.mode = mode
        if (mode === "timed" && !root.sceneDraft.steps) root.sceneDraft.steps = []
        root.markSceneDirty()
    }

    function setSceneEndMode(index) {
        const modes = ["hold", "repeat"]
        if (index < 0 || index >= modes.length) return
        if (!root.sceneDraft.playback) root.sceneDraft.playback = {}
        root.sceneDraft.playback.end_mode = modes[index]
        root.sceneDraft.playback.repeat = modes[index] === "repeat"
        root.markSceneDirty()
    }

    function addSceneStep() {
        if (root.sceneDraft.mode !== "timed" || !backend) return
        if (!root.sceneDraft.steps) root.sceneDraft.steps = []
        const base = root.sceneDraft.preset || {on: true, brightness: 100, color: {mode: "rgb", value: "#FFFFFF"}}
        const step = {
            id: backend.newStepId(),
            on: base.on !== undefined ? base.on : true,
            brightness: base.brightness !== undefined ? base.brightness : 100,
            color: JSON.parse(JSON.stringify(base.color || {mode: "rgb", value: "#FFFFFF"})),
            delay: 1000
        }
        root.sceneDraft.steps.push(step)
        const open = Object.assign({}, root.sceneOpenSteps)
        open[step.id] = true                 // une nouvelle step est dépliée
        root.sceneOpenSteps = open
        root.markSceneDirty()
    }

    function removeSceneStep(index) {
        const steps = root.sceneSteps()
        if (index < 0 || index >= steps.length) return
        const removed = steps[index]
        steps.splice(index, 1)
        const open = Object.assign({}, root.sceneOpenSteps)
        delete open[removed.id]
        root.sceneOpenSteps = open
        root.markSceneDirty()
    }

    function toggleSceneStep(id) {
        const open = Object.assign({}, root.sceneOpenSteps)
        open[id] = !open[id]
        root.sceneOpenSteps = open
    }

    function updateSceneStep(index, field, value) {
        if (root.sceneDraft.mode !== "timed") return
        const steps = root.sceneSteps()
        if (index < 0 || index >= steps.length) return
        steps[index][field] = value
        root.markSceneDirty()
    }

    function setSceneStepDelay(index, value) {
        const delay = Math.max(1000, Math.min(60000, Math.round(Number(value) || 1000)))
        root.updateSceneStep(index, "delay", delay)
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
        function onDiagnosticLog(event) { root.addDiagnosticLog(event) }
        function onDiagnosticBusyChanged(busy) { root.diagnosticBusy = busy }
    }

    header: AppHeader {
        app: root
        backendApi: backend
    }

    RowLayout {
        anchors.fill: parent
        anchors.margins: 12
        spacing: 14

        // ---------- sidebar ----------
        Sidebar {
            app: root
            backendApi: backend
            onAddLampRequested: provDialog.open()
        }

        // ---------- panneau détail lampe ----------
        LightPanel {
            id: bulbPane
            app: root
            backendApi: backend
        }

        // ---------- panneau détail room ----------
        RoomPanel {
            id: roomPane
            app: root
            backendApi: backend
        }

        // ---------- panneau d'édition d'une scene ----------
        ScenePanel {
            id: scenePane
            app: root
        }

        // ---------- panneau settings ----------
        SettingsPanel {
            id: settingsPane
            appRoot: root
            backendService: backend
        }
    }

    // ---------- wizard provisioning (lampe reset), en 3 étapes ----------
    ProvDialog {
        id: provDialog
        app: root
        backendApi: backend
    }

    // ---------- confirmation suppression de room ----------
    RoomDeleteDialog {
        id: roomDelDialog
        app: root
        backendApi: backend
        room: roomPane.room
    }

    // ---------- dialog création / édition de room ----------
    RoomDialog {
        id: roomDialog
        app: root
        backendApi: backend
    }

    Component.onCompleted: { root.refreshRooms(); root.refreshScenes(); if (backend) root.quickColors = backend.quickColors() }
}
