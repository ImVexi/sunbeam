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
            title: "Overview"
            subtitle: "What this machine is doing right now."
            AppButton {
                text: controller.streamLive ? "Stop stream" : "Start stream"
                primary: !controller.streamLive
                onClicked: controller.streamLive ? controller.stopStream() : controller.startStream()
            }
            AppButton {
                text: "Refresh"
                onClicked: controller.refresh()
            }
        }

        Text {
            text: "Not connected to a display service"
            visible: controller.lastError !== ""
            color: controller.theme.bad
            font.pixelSize: 12
        }

        Card {
            heading: "Status"
            FormRow {
                label: "Sunshine"
                Text {
                    text: controller.sunshineStatus || "unknown"
                    color: controller.sunshineStatus === "running" ? controller.theme.good : controller.theme.warn
                    font.pixelSize: 13
                    font.bold: true
                }
            }
            FormRow {
                label: "Stream"
                StatusPill {
                    label: controller.streamLive ? "LIVE" : "IDLE"
                    tone: controller.streamLive ? controller.theme.good : controller.theme.textDim
                }
            }
            FormRow {
                label: "Display mode"
                Text {
                    text: controller.displayMode === "only" ? "iPad only"
                        : controller.displayMode === "extended" ? "Extended"
                        : "Idle"
                    color: controller.theme.text
                    font.pixelSize: 13
                }
            }
            FormRow {
                label: "Resolution"
                Text {
                    text: controller.resolution || "automatic"
                    color: controller.theme.text
                    font.pixelSize: 13
                }
            }
            FormRow {
                label: "Host address"
                Text {
                    text: controller.hostAddress || "unknown"
                    color: controller.theme.textDim
                    font.pixelSize: 13
                }
            }
        }

        Card {
            heading: "Connection"
            hint: "The interface the iPad reaches this machine on."
            FormRow {
                label: "Interface"
                ComboBox {
                    implicitWidth: 280
                    model: controller.connections.map(function (c) { return c.name || c.interface || c })
                    onActivated: {
                        var list = controller.connections
                        var item = list[currentIndex]
                        controller.selectConnection(item.interface !== undefined ? item.interface : item)
                    }
                }
            }
        }

        Card {
            heading: "Needs attention"
            hint: "These items stop parts of Sunbeam from working. Install the missing package, then re-check."
            visible: controller.warnings.length > 0
            Repeater {
                model: controller.warnings
                delegate: Text {
                    required property var modelData
                    text: "• " + modelData
                    color: controller.theme.warn
                    font.pixelSize: 12
                    wrapMode: Text.WordWrap
                    Layout.fillWidth: true
                }
            }
            AppButton {
                text: "Re-check environment"
                onClicked: controller.refreshEnvironment()
            }
        }

        Item { Layout.fillHeight: true }
    }
}
