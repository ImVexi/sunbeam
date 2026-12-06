import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import ".."
import "../components"

Item {
    id: page
    implicitHeight: contentColumn.implicitHeight + 56
    implicitWidth: 720

    readonly property var bands: ["2.4GHz", "5GHz", "6GHz"]
    readonly property var widths: [20, 40, 80, 160, 320]
    readonly property var hotspotState: controller.hotspotStatus || ({})
    readonly property var network: controller.networkState || ({})
    readonly property var path: network.path || ({})
    readonly property var preferenceOptions: network.preference_options || []
    readonly property string pathLabel: {
        var kind = ({ "usb": "USB-C", "ethernet": "Ethernet",
                      "wifi": "Wi-Fi", "hotspot": "Hotspot" })[path.kind] || ""
        if (!path.interface) return "No link"
        return kind ? kind + " · " + path.interface : path.interface
    }
    readonly property string pathReason: path.reason || "No interface is carrying a client right now."
    // Why a saved preference is not in force, in words, instead of a silent fallback.
    readonly property string preferenceNote: {
        var opts = preferenceOptions
        var chosen = network.preferred || "auto"
        for (var i = 0; i < opts.length; i++) {
            if (opts[i].value === chosen) {
                if (!opts[i].enabled)
                    return "Saved: " + opts[i].label + ". " + opts[i].reason +
                           " Automatic is used until it returns."
                return opts[i].reason || ""
            }
        }
        return ""
    }
    property string selectedBand: "5GHz"
    property int selectedChannel: 0
    property int selectedWidth: 80
    property string lastError: ""

    // The cable link, so the page can name the USB generation in use instead of
    // leaving "USB 2.0 vs 3.x" to guesswork.
    readonly property var usbLink: {
        // connectionMatrix is the live link list from the service; controller.connections
        // is the display-candidate probe and goes stale the moment a cable is pulled.
        var list = controller.connectionMatrix || []
        for (var i = 0; i < list.length; i++) {
            if (list[i].kind === "usb") return list[i]
        }
        return ({})
    }
    property string sharedError: ""

    function rowsFor(group) {
        var out = []
        var all = controller.sunshineRows || []
        for (var i = 0; i < all.length; i++) {
            if (all[i].group === group) out.push(all[i])
        }
        return out
    }

    ColumnLayout {
        id: contentColumn
        anchors.left: parent.left
        anchors.right: parent.right
        anchors.top: parent.top
        anchors.margins: 28
        spacing: 16

        PageHeader {
            Layout.fillWidth: true
            title: "Network"
            subtitle: "How the Client reaches this Host, and how fast that path is."
        }

        Card {
            heading: "Client link"
            hint: "The active path is chosen from the links that are up. A preference only moves it while that transport is connected."

            FormRow {
                label: "Active link"
                RowLayout {
                    spacing: 10
                    StatusPill {
                        label: page.pathLabel
                        tone: page.path.interface ? controller.theme.good : controller.theme.warn
                    }
                    Text {
                        Layout.maximumWidth: 320
                        text: page.pathReason
                        color: controller.theme.textDim
                        font.pixelSize: 11
                        wrapMode: Text.WordWrap
                    }
                }
            }

            FormRow {
                label: "Connection priority"
                description: "Preference, not the current state. Applies at once while the chosen transport is up."
                ComboBox {
                    id: priorityBox
                    implicitWidth: 240
                    textRole: "label"
                    valueRole: "value"
                    model: page.preferenceOptions
                    currentIndex: {
                        var opts = page.preferenceOptions
                        var chosen = page.network.preferred || "auto"
                        for (var i = 0; i < opts.length; i++) {
                            if (opts[i].value === chosen) return i
                        }
                        return 0
                    }
                    onActivated: controller.setConnectionPreference(currentValue)
                }
            }
            Text {
                visible: page.preferenceNote !== ""
                text: page.preferenceNote
                color: controller.theme.textFaint
                font.pixelSize: 11
                wrapMode: Text.WordWrap
                Layout.fillWidth: true
            }

            FormRow {
                label: "Address"
                Text {
                    text: controller.hostAddress || "Unavailable"
                    color: controller.theme.text
                    font.pixelSize: 13
                }
            }

            FormRow {
                label: "USB link"
                visible: page.usbLink.interface !== undefined
                Text {
                    text: page.usbLink.detail
                        ? page.usbLink.detail
                        : (page.usbLink.interface || "")
                    color: controller.theme.text
                    font.pixelSize: 13
                    font.bold: true
                }
            }
        }

        Card {
            heading: "Hotspot alongside Wi-Fi"
            hint: "Serves the access point on the channel your Wi-Fi is already using, so the uplink stays connected. Windows does the same thing. Radar-protected channels are refused by the radio, not by this app."

            FormRow {
                label: "State"
                Text {
                    text: controller.sharedHotspot.active
                        ? "serving " + (controller.sharedHotspot.ssid || "") + " on " +
                          (controller.sharedHotspot.band || "") + " ch " + controller.sharedHotspot.channel
                        : "off"
                    color: controller.sharedHotspot.active ? controller.theme.good : controller.theme.textDim
                    font.pixelSize: 13
                    font.bold: controller.sharedHotspot.active
                }
            }
            FormRow {
                label: "Controls"
                description: "Stop is available only while the shared hotspot is running."
                RowLayout {
                    spacing: 8
                    AppButton {
                        text: "Start alongside"
                        onClicked: {
                            page.sharedError = controller.startSharedHotspot("Sunbeam", "")
                        }
                    }
                    AppButton {
                        text: "Stop"
                        enabled: controller.sharedHotspot.active
                        onClicked: controller.stopSharedHotspot()
                    }
                }
            }
            Text {
                visible: page.sharedError !== ""
                text: page.sharedError
                color: controller.theme.warn
                font.pixelSize: 11
                wrapMode: Text.WordWrap
                Layout.fillWidth: true
            }
        }

        Card {
            heading: "Hotspot"
            hint: "The Wi-Fi radio can join a network or serve one, not both — starting the hotspot drops the current uplink."

            FormRow {
                label: "State"
                Text {
                    text: page.hotspotState.active ? "serving " + (page.hotspotState.ssid || "a network")
                                                   : "off"
                    color: page.hotspotState.active ? controller.theme.good : controller.theme.textDim
                    font.pixelSize: 13
                    font.bold: page.hotspotState.active
                }
            }
            FormRow {
                label: "Band"
                ComboBox {
                    implicitWidth: 160
                    model: page.bands
                    Component.onCompleted: currentIndex = page.bands.indexOf(page.selectedBand)
                    onActivated: page.selectedBand = currentText
                }
            }
            FormRow {
                label: "Width"
                description: "Wider is faster up close and degrades sooner with distance."
                ComboBox {
                    implicitWidth: 160
                    model: page.widths.map(function (w) { return w + " MHz" })
                    Component.onCompleted: currentIndex = page.widths.indexOf(page.selectedWidth)
                    onActivated: page.selectedWidth = page.widths[currentIndex]
                }
            }
            FormRow {
                label: "Channel"
                description: "0 lets the system choose a quiet channel."
                SpinBox {
                    implicitWidth: 140
                    from: 0
                    to: 233
                    value: page.selectedChannel
                    onValueModified: page.selectedChannel = value
                }
            }
            FormRow {
                label: "Control"
                description: "Stop is available only while the hotspot is running."
                RowLayout {
                    spacing: 8
                    AppButton {
                        text: page.hotspotState.active ? "Restart" : "Start"
                        primary: !page.hotspotState.active
                        onClicked: {
                            page.lastError = controller.enableHotspot(
                                "Sunbeam", page.selectedBand,
                                page.selectedChannel, page.selectedWidth, "")
                        }
                    }
                    AppButton {
                        text: "Stop"
                        danger: true
                        enabled: page.hotspotState.active
                        onClicked: controller.disableHotspot()
                    }
                }
            }
            Text {
                visible: page.lastError !== ""
                text: page.lastError
                color: controller.theme.bad
                font.pixelSize: 11
                wrapMode: Text.WordWrap
                Layout.fillWidth: true
            }
        }

        Card {
            heading: "Automation"
            hint: "Rules that start or stop the hotspot on their own."
            Repeater {
                model: controller.automationRules
                delegate: FormRow {
                    required property var modelData
                    label: ({
                        "lan_lost": "Hotspot when the wire is gone",
                        "lan_back": "Drop the hotspot when the wire returns",
                        "schedule": "Evening window",
                        "while_streaming": "Keep the hotspot up while streaming"
                    })[modelData.kind] || modelData.kind
                    description: modelData.kind === "schedule"
                        ? ((modelData.params && modelData.params.start) || "") + " – " +
                          ((modelData.params && modelData.params.end) || "")
                        : ""
                    Toggle {
                        checked: modelData.enabled
                        onToggled: function (value) { controller.setAutomationEnabled(modelData.id, value) }
                    }
                }
            }
        }

        Card {
            heading: "Sunshine network"
            Repeater {
                model: page.rowsFor("network")
                delegate: SunField {
                    required property var modelData
                    field: modelData
                }
            }
        }

        Card {
            heading: "Measured throughput"
            hint: "Run the speed test from the Client or web panel — it measures the link that Client is actually using."
            FormRow {
                label: "Download"
                Text {
                    text: (controller.speedSummary.last && controller.speedSummary.last.down_mbps)
                        ? controller.speedSummary.last.down_mbps + " Mbps" : "not measured yet"
                    color: controller.theme.text
                    font.pixelSize: 13
                }
            }
            FormRow {
                label: "Upload"
                Text {
                    text: (controller.speedSummary.last && controller.speedSummary.last.up_mbps)
                        ? controller.speedSummary.last.up_mbps + " Mbps" : "—"
                    color: controller.theme.text
                    font.pixelSize: 13
                }
            }
            FormRow {
                label: "Latency / jitter"
                Text {
                    text: (controller.speedSummary.last && controller.speedSummary.last.latency_ms)
                        ? controller.speedSummary.last.latency_ms + " ms / " +
                          controller.speedSummary.last.jitter_ms + " ms"
                        : "—"
                    color: controller.theme.text
                    font.pixelSize: 13
                }
            }
            FormRow {
                label: "Measured over"
                Text {
                    text: (controller.speedSummary.last && controller.speedSummary.last.method)
                        ? controller.speedSummary.last.method : "—"
                    color: controller.theme.textDim
                    font.pixelSize: 13
                }
            }
        }

        Item { Layout.fillHeight: true }
    }
}
