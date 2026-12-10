// Everything a card shows, as plain values: the KDE sensors (ksystemstats, every 2 s) for load, speed, memory
// and network, ../code/data.sh (every 3 s) for lm-sensors, fans, drives, programs and the connection.
// Only what the card needs is asked for. The preview (PlunderGearTests) fills the same names with made-up values.
import QtQuick
import org.kde.ksysguard.sensors as Sensors
import org.kde.plasma.plasma5support as P5Support

Item {
    id: d
    property string card: "cpu"
    property bool detailed: true
    property int gpuIndex: 0
    property string gpuNameGiven: ""
    readonly property int length: 60

    readonly property bool needCpu: card === "cpu" || card === "programs" || card === "cooling" || card === "fans"
    readonly property bool needGpu: card === "gpu"
    readonly property bool needMem: card === "memory"
    readonly property bool needNet: card === "network"
    readonly property bool needDisk: card === "drives"
    readonly property string gp: "gpu/gpu" + gpuIndex + "/"

    // ---------------- values the cards read ----------------
    property real cpuLoad: NaN
    property real cpuTemp: NaN
    property real cpuTempMax: NaN
    property real cpuTempSens: NaN      // lm-sensors' reading, when KDE has none
    property real cpuMhz: NaN
    property string cpuName: ""
    property int threads: 0
    property var threadLoads: []
    property var cpuHist: []

    property real gpuLoad: NaN
    property real gpuTemp: NaN
    property real gpuHot: NaN
    property real gpuMemTemp: NaN
    property real gpuWatts: NaN
    property real gpuMhz: NaN
    property real gpuFanRpm: NaN
    property real gpuFanPct: NaN
    property real vramUsed: NaN
    property real vramTotal: NaN
    property string gpuName: gpuNameGiven
    property var gpuHist: []

    property real memUsed: NaN
    property real memTotal: NaN
    property real memApps: NaN
    property real memCache: NaN
    property real swapUsed: NaN
    property real swapTotal: NaN
    property var moduleTemps: []
    property var memHist: []

    property string netState: ""
    property string netDev: ""
    property string netType: ""
    property string netName: ""
    property string ip: ""
    property real wifiSignal: NaN
    property real ping: NaN
    property real down: NaN
    property real up: NaN
    property real totalDown: NaN
    property real totalUp: NaN
    property var downHist: []
    property var upHist: []

    property real diskRead: NaN
    property real diskWrite: NaN
    property var readHist: []
    property var writeHist: []
    property var drives: []         // [{dev, model, spinning, size, temp}]
    property var mounts: []         // [{where, size, used, spinning, model, temp}]
    property var programs: []       // [{name, cpu, mem}]
    property var cooling: []        // [{caption, value, level}] level: temp / plain
    property var fans: []           // [{caption, value}] the other fans (detailed cooling)
    property var allFans: []        // [{caption, short, value}] every fan that turns (the Fans card, user 12-09)
    property bool sensRead: false   // lm-sensors answered once: "nothing there" can be said

    // ---------------- KDE sensors ----------------
    component Sz: Sensors.Sensor { updateRateLimit: 2000 }
    function v(s) { return s.status === Sensors.Sensor.Ready && s.value !== undefined && s.value !== null ? Number(s.value) : NaN }
    Sz { id: sCpu; sensorId: d.needCpu ? "cpu/all/usage" : "" }
    Sz { id: sCpuT; sensorId: d.needCpu ? "cpu/all/averageTemperature" : "" }
    Sz { id: sCpuTM; sensorId: d.needCpu && d.detailed ? "cpu/all/maximumTemperature" : "" }
    Sz { id: sCpuF; sensorId: d.needCpu ? "cpu/all/averageFrequency" : "" }
    Instantiator {
        id: perThread
        model: d.card === "cpu" && d.detailed ? d.threads : 0
        delegate: Sz { required property int index; sensorId: "cpu/cpu" + index + "/usage" }
    }
    Sz { id: sGpu; sensorId: d.needGpu ? d.gp + "usage" : "" }
    Sz { id: sGpuT; sensorId: d.needGpu ? d.gp + "temperature" : "" }
    Sz { id: sGpuH; sensorId: d.needGpu ? d.gp + "temp2" : "" }
    Sz { id: sGpuM; sensorId: d.needGpu ? d.gp + "temp3" : "" }
    Sz { id: sGpuW; sensorId: d.needGpu ? d.gp + "power" : "" }
    Sz { id: sGpuF; sensorId: d.needGpu ? d.gp + "coreFrequency" : "" }
    Sz { id: sGpuFan; sensorId: d.needGpu ? d.gp + "fan1" : "" }
    Sz { id: sVram; sensorId: d.needGpu ? d.gp + "usedVram" : "" }
    Sz { id: sVramT; sensorId: d.needGpu ? d.gp + "totalVram" : "" }
    Sz { id: sGpuN; sensorId: d.needGpu ? d.gp + "name" : "" }
    Sz { id: sMem; sensorId: d.needMem ? "memory/physical/used" : "" }
    Sz { id: sMemT; sensorId: d.needMem || d.card === "programs" ? "memory/physical/total" : "" }
    Sz { id: sMemA; sensorId: d.needMem ? "memory/physical/application" : "" }
    Sz { id: sMemC; sensorId: d.needMem ? "memory/physical/cache" : "" }
    Sz { id: sSwap; sensorId: d.needMem ? "memory/swap/used" : "" }
    Sz { id: sSwapT; sensorId: d.needMem ? "memory/swap/total" : "" }
    Sz { id: sDown; sensorId: d.needNet ? "network/all/download" : "" }
    Sz { id: sUp; sensorId: d.needNet ? "network/all/upload" : "" }
    Sz { id: sDownT; sensorId: d.needNet && d.detailed ? "network/all/totalDownload" : "" }
    Sz { id: sUpT; sensorId: d.needNet && d.detailed ? "network/all/totalUpload" : "" }
    Sz { id: sIp; sensorId: d.needNet && d.netDev ? "network/" + d.netDev + "/ipv4address" : "" }
    Sz { id: sSig; sensorId: d.needNet && d.netDev && d.netType === "wifi" ? "network/" + d.netDev + "/signal" : "" }
    Sz { id: sRead; sensorId: d.needDisk ? "disk/all/read" : "" }
    Sz { id: sWrite; sensorId: d.needDisk ? "disk/all/write" : "" }

    function push(a, x) { var t = (a || []).slice(-(length - 1)); t.push(isNaN(x) ? 0 : x); return t }

    Timer {
        interval: 2000; running: true; repeat: true; triggeredOnStart: true
        onTriggered: {
            if (d.needCpu) {
                d.cpuLoad = d.v(sCpu)
                var t = d.v(sCpuT)
                d.cpuTemp = !isNaN(t) && t > 0 ? t : d.cpuTempSens
                d.cpuTempMax = d.v(sCpuTM)
                d.cpuMhz = d.v(sCpuF)
                d.cpuHist = d.push(d.cpuHist, d.cpuLoad)
                var l = []
                for (var i = 0; i < perThread.count; i++) l.push(d.v(perThread.objectAt(i)) || 0)
                d.threadLoads = l
            }
            if (d.needGpu) {
                d.gpuLoad = d.v(sGpu); d.gpuTemp = d.v(sGpuT); d.gpuHot = d.v(sGpuH); d.gpuMemTemp = d.v(sGpuM)
                d.gpuWatts = d.v(sGpuW); d.gpuMhz = d.v(sGpuF); d.gpuFanRpm = d.v(sGpuFan)
                d.vramUsed = d.v(sVram); d.vramTotal = d.v(sVramT)
                if (d.gpuNameGiven === "" && sGpuN.status === Sensors.Sensor.Ready && sGpuN.value) {
                    var n = String(sGpuN.value), m = n.match(/\[(.*)\]/)
                    d.gpuName = (m ? m[1] : n).split("/")[0].trim()
                }
                d.gpuHist = d.push(d.gpuHist, d.gpuLoad)
            }
            if (d.needMem) {
                d.memUsed = d.v(sMem); d.memTotal = d.v(sMemT); d.memApps = d.v(sMemA); d.memCache = d.v(sMemC)
                d.swapUsed = d.v(sSwap); d.swapTotal = d.v(sSwapT)
                d.memHist = d.push(d.memHist, 100 * (d.memUsed || 0) / Math.max(1, d.memTotal || 1))
            }
            if (d.card === "programs") d.memTotal = d.v(sMemT)
            if (d.needNet) {
                d.down = d.v(sDown); d.up = d.v(sUp); d.totalDown = d.v(sDownT); d.totalUp = d.v(sUpT)
                d.ip = sIp.status === Sensors.Sensor.Ready && sIp.value ? String(sIp.value) : ""
                d.wifiSignal = d.v(sSig)
                d.downHist = d.push(d.downHist, d.down); d.upHist = d.push(d.upHist, d.up)
            }
            if (d.needDisk) {
                d.diskRead = d.v(sRead); d.diskWrite = d.v(sWrite)
                d.readHist = d.push(d.readHist, d.diskRead); d.writeHist = d.push(d.writeHist, d.diskWrite)
            }
        }
    }

    // ---------------- data.sh ----------------
    readonly property string codeDir: Qt.resolvedUrl("../code/").toString().replace(/^file:\/\//, "")
    readonly property string parts: {
        var p = []
        if (needCpu) p.push("cpu", "sens")
        if (card === "cooling" || card === "fans") p.push("pwm")
        if (needGpu) p.push("pwm")
        if (needMem) p.push("sens")
        if (needNet) p.push("net", detailed ? "ping" : "")
        if (needDisk) p.push("drv")
        if (card === "programs") p.push("top")
        if (card === "space") p.push("disk")
        return p.join(" ")
    }
    property bool running: false
    P5Support.DataSource {
        id: runner
        engine: "executable"
        connectedSources: []
        onNewData: (source, data) => {
            disconnectSource(source)
            d.running = false
            d.read(data["stdout"] || "")
        }
    }
    Timer {
        interval: 3000; running: d.parts !== ""; repeat: true; triggeredOnStart: true
        onTriggered: {
            if (d.running) return
            d.running = true
            runner.connectSource("TOPN=" + (d.detailed ? 6 : 3) + " sh '" + d.codeDir + "data.sh' " + d.parts + " #" + (Math.floor(Date.now() / 1000) % 64))
        }
    }

    function read(text) {
        var progs = [], mnt = [], drv = [], pwm = {}, sens = null
        text.split("\n").forEach(function (line) {
            var r = line.split("|")
            if (r[0] === "CPU") { cpuName = r[1] || ""; threads = parseInt(r[2]) || 0 }
            else if (r[0] === "NET") { netState = r[1] || ""; netDev = r[2] || ""; netType = r[3] || ""; netName = r[4] || "" }
            else if (r[0] === "PING") ping = r[1] ? parseFloat(r[1]) : NaN
            else if (r[0] === "TOP" && r.length >= 4) progs.push({ name: r[1], cpu: parseFloat(r[2]) || 0, mem: (parseFloat(r[3]) || 0) * 1024 })
            else if (r[0] === "DISK" && r.length >= 7) mnt.push({ where: r[1], size: parseFloat(r[2]) || 0, used: parseFloat(r[3]) || 0,
                                                            spinning: r[4] === "1", model: r[5], temp: r[6] ? parseFloat(r[6]) : NaN })
            else if (r[0] === "DRV" && r.length >= 6) drv.push({ dev: r[1], model: r[2], spinning: r[3] === "1", size: parseFloat(r[4]) || 0,
                                                           temp: r[5] ? parseFloat(r[5]) : NaN })
            else if (r[0] === "PWM" && r.length >= 4) pwm[r[1] + "|" + r[2]] = parseInt(r[3])
            else if (r[0] === "SENS") { try { sens = JSON.parse(r.slice(1).join("|")) } catch (e) { sens = null } }
        })
        if (card === "programs") programs = progs
        if (card === "space" && JSON.stringify(mnt) !== JSON.stringify(mounts)) mounts = mnt
        if (needDisk && JSON.stringify(drv) !== JSON.stringify(drives)) drives = drv
        if (needGpu && pwm["amdgpu|1"] !== undefined) gpuFanPct = pwm["amdgpu|1"]
        if (sens) fromSensors(sens, pwm)
    }

    // lm-sensors JSON: processor temperature when KDE has none, memory modules, the liquid cooler and fans
    function first(f, prefix) {
        for (var key in f) if (key.indexOf(prefix) === 0 && /_input$/.test(key)) return f[key]
        return undefined
    }
    function fromSensors(j, pwm) {
        var speed = function (chip, f) {       // the control % when the chip gives a pwm (fanN <-> pwmN), else RPM
            for (var key in f) {
                var m = /^fan(\d+)_input$/.exec(key)
                if (!m) continue
                for (var p in pwm) if (p.split("|")[1] === m[1] && chip.indexOf(p.split("|")[0] + "-") === 0) return pwm[p] + "%"
                return f[key] > 0 ? Math.round(f[key]) + " RPM" : "stopped"
            }
            return undefined
        }
        var aio = [], others = [], mods = [], cpuT = NaN, every = []
        var nice = function (label) {          // "fan2" -> "Fan 2", "CPU_FAN" -> "Processor fan"
            if (/cpu/i.test(label)) return { caption: "Processor fan", short: "Processor" }
            var m = /^fan\s*(\d+)$/i.exec(label)
            if (m) return { caption: "Fan " + m[1], short: "Fan " + m[1] }
            var t = label.replace(/_/g, " ")
            return { caption: t, short: t }
        }
        Object.keys(j).sort().forEach(function (chip) {
            var c = j[chip]
            if (/^(spd5118|jc42|ee1004)/.test(chip)) {
                var t = first(c.temp1 || {}, "temp")
                if (t !== undefined) mods.push(t)
                return
            }
            if (/^(k10temp|zenpower|coretemp|cpu_thermal)/.test(chip)) {
                var want = c.Tctl || c.Tdie || c["Package id 0"] || c.temp1
                var ct = want ? first(want, "temp") : undefined
                if (ct !== undefined && isNaN(cpuT)) cpuT = ct
                return
            }
            if (/^(amdgpu|nouveau|radeon)/.test(chip)) {           // the graphics card's fan (often stopped at rest)
                for (var gl in c) {
                    var gf = c[gl]
                    if (typeof gf !== "object" || first(gf, "fan") === undefined) continue
                    var gp = pwm[chip.split("-")[0] + "|1"]
                    var gv = first(gf, "fan") > 0 ? (gp !== undefined ? gp + "%" : Math.round(first(gf, "fan")) + " RPM")
                                                   : "stopped"
                    every.push({ caption: "Graphics card", short: "Graphics", value: gv, rank: 3 })
                    break
                }
                return
            }
            if (/^(nvme|drivetemp|i915|xe-)/.test(chip)) return
            // an AIO's / a loop's own chip (not a fan hub or power supply of the same brand - test 12-09)
            var liquid = /^(kraken|d5next|highflownext|highflow|aquastreamult|aquastreamxt|leakshield|asetek|corsair_hydro|hydro_platinum)/i.test(chip)
            for (var label in c) {
                var f = c[label]
                if (typeof f !== "object") continue
                if (/coolant|liquid|water/i.test(label)) {
                    var h = first(f, "temp")
                    if (h !== undefined) aio.push({ caption: "Coolant", value: h.toFixed(1) + "°C", temp: h })
                } else if (/pump/i.test(label)) {
                    var p = speed(chip, f); if (p !== undefined) aio.push({ caption: "Pump", value: p, temp: NaN })
                    if (p !== undefined) every.push({ caption: "Pump", short: "Pump", value: p, rank: 1 })
                } else if (/flow/i.test(label)) {
                    var fl = first(f, "fan") || first(f, "flow")
                    if (fl !== undefined) aio.push({ caption: "Flow", value: Math.round(fl) + " l/h", temp: NaN })
                } else if (/fan/i.test(label) && first(f, "fan") !== undefined) {
                    var s = speed(chip, f)
                    if (s === undefined) continue
                    if (liquid) {
                        aio.push({ caption: "Radiator fans", short: "Radiator", value: s, temp: NaN })
                        every.push({ caption: "Radiator fans", short: "Radiator", value: s, rank: 2 })
                    } else if (first(f, "fan") > 0) {
                        others.push({ caption: label.replace(/_/g, " "), value: s })
                        var n = nice(label)
                        every.push({ caption: n.caption, short: n.short, value: s, rank: /cpu/i.test(label) ? 0 : 4 })
                    }
                }
            }
        })
        moduleTemps = mods
        cpuTempSens = cpuT
        if (isNaN(cpuTemp)) cpuTemp = cpuT
        var order = { "Coolant": 0, "Pump": 1, "Radiator fans": 2, "Flow": 3 }
        aio.sort(function (a, b) { return order[a.caption] - order[b.caption] })
        cooling = aio
        fans = others
        every.sort(function (a, b) { return a.rank - b.rank })
        if (JSON.stringify(every) !== JSON.stringify(allFans)) allFans = every
        sensRead = true
    }
}
