import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import ".."
import "../components"

Item {
    id: page
    implicitHeight: contentColumn.implicitHeight + 56
    implicitWidth: 720

    ColumnLayout {
        id: contentColumn
        anchors.left: parent.left
        anchors.right: parent.right
        anchors.top: parent.top
        anchors.margins: 28
        spacing: 16

        PageHeader {
            Layout.fillWidth: true
            title: "Telemetry"
            subtitle: "What the stream is costing, measured rather than guessed."
            AppButton {
                text: "Export CSV"
                onClicked: controller.exportTelemetry()
            }
            AppButton {
                text: "Refresh"
                onClicked: controller.refresh()
            }
        }

        Card {
            heading: "Sample target"
            FormRow {
                label: "Collect from"
                Segmented {
                    value: controller.telemetryTarget
                    options: [
                        { key: "laptop", label: "Laptop" },
                        { key: "ipad", label: "iPad" },
                        { key: "both", label: "Both" }
                    ]
                    onPicked: controller.setTelemetryTarget(value)
                }
            }
        }

        Card {
            id: connectionsCard
            heading: "Connections"
            hint: "Every link this machine has, whether it is carrying traffic, and how it is performing."

            function rate(bits) {
                if (!bits || bits < 1) return "0 bps"
                if (bits < 1e3) return Math.round(bits) + " bps"
                if (bits < 1e6) return (bits / 1e3).toFixed(0) + " kbps"
                if (bits < 1e9) return (bits / 1e6).toFixed(1) + " Mbps"
                return (bits / 1e9).toFixed(2) + " Gbps"
            }

            Repeater {
                model: controller.connectionMatrix
                delegate: Rectangle {
                    required property var modelData
                    Layout.fillWidth: true
                    implicitHeight: row.implicitHeight + 20
                    radius: 8
                    color: modelData.state === "in-use" ? controller.theme.surfaceAlt : "transparent"
                    border.width: 1
                    border.color: modelData.state === "in-use" ? controller.theme.accent : controller.theme.border

                    RowLayout {
                        id: row
                        anchors.fill: parent
                        anchors.margins: 12
                        spacing: 12

                        ColumnLayout {
                            Layout.preferredWidth: 200
                            spacing: 2
                            Text {
                                text: modelData.name
                                color: controller.theme.text
                                font.pixelSize: 13
                                font.bold: true
                            }
                            Text {
                                text: modelData.interface + (modelData.ip ? " · " + modelData.ip : "")
                                color: controller.theme.textFaint
                                font.pixelSize: 11
                            }
                        }

                        StatusPill {
                            label: modelData.state
                            tone: modelData.state === "in-use" ? controller.theme.good
                                : modelData.state === "idle" ? controller.theme.warn
                                : controller.theme.textFaint
                        }

                        ColumnLayout {
                            Layout.preferredWidth: 170
                            spacing: 2
                            Text {
                                text: "↓ " + connectionsCard.rate(modelData.rx_bps) + "   ↑ " + connectionsCard.rate(modelData.tx_bps)
                                color: controller.theme.text
                                font.pixelSize: 12
                            }
                            Text {
                                text: modelData.state === "unavailable" ? "no link"
                                    : (modelData.latency_ms !== null && modelData.latency_ms !== undefined
                                        ? modelData.latency_ms + " ms · jitter " + modelData.jitter_ms + " ms"
                                        : "not measured")
                                color: controller.theme.textFaint
                                font.pixelSize: 11
                            }
                        }

                        Text {
                            Layout.fillWidth: true
                            text: modelData.kind === "usb"
                                ? (modelData.generation
                                    ? modelData.generation + (modelData.speed_mbps
                                        ? " · " + modelData.speed_mbps + " Mb/s" : "")
                                    : "USB")
                                : (modelData.kind === "wifi" || modelData.kind === "hotspot"
                                    ? [modelData.band, modelData.channel ? "ch " + modelData.channel : "",
                                       modelData.width_mhz ? modelData.width_mhz + " MHz" : ""]
                                        .filter(function (part) { return part }).join(" · ")
                                    : "")
                            color: controller.theme.textDim
                            font.pixelSize: 11
                            horizontalAlignment: Text.AlignRight
                        }
                    }
                }
            }

            Text {
                visible: controller.connectionMatrix.length === 0
                text: "No interfaces detected."
                color: controller.theme.textFaint
                font.pixelSize: 12
            }
        }

        Card {
            heading: "Live metrics"
            hint: "A metric that reports OK while nothing arrives is the failure this page exists to catch."
            Repeater {
                model: controller.telemetryRows
                delegate: FormRow {
                    required property var modelData
                    label: modelData.label
                    description: modelData.unit || ""
                    StatusPill {
                        label: modelData.value + ""
                        tone: modelData.health === "bad" ? controller.theme.bad
                            : modelData.health === "warn" ? controller.theme.warn
                            : controller.theme.good
                    }
                }
            }
            Text {
                visible: controller.telemetryRows.length === 0
                text: "No samples yet."
                color: controller.theme.textFaint
                font.pixelSize: 12
            }
        }

        Item { Layout.fillHeight: true }
    }
}
