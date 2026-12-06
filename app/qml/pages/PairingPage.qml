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
            title: "Pairing"
            subtitle: "Register Moonlight clients, and devices that use the web interface."
            AppButton {
                text: "Refresh"
                onClicked: controller.refresh()
            }
        }

        Card {
            heading: "Remote interface"
            hint: "This address stays the same whether the laptop is on Wi-Fi, ethernet, or hosting its own hotspot."
            FormRow {
                label: "Address"
                Text {
                    text: controller.remoteRunning ? controller.remoteUrl
                        : (controller.remoteError !== "" ? "not running — " + controller.remoteError : "not running")
                    color: controller.remoteRunning ? controller.theme.text : controller.theme.bad
                    font.pixelSize: 13
                    font.bold: true
                    textFormat: Text.PlainText
                }
            }
            FormRow {
                label: "Backup"
                description: "Use these if a device cannot resolve the name above."
                Column {
                    spacing: 2
                    Repeater {
                        model: controller.remoteAlternates
                        delegate: Text {
                            required property var modelData
                            text: modelData
                            color: controller.theme.textDim
                            font.pixelSize: 11
                            textFormat: Text.PlainText
                        }
                    }
                }
            }
            FormRow {
                label: "Pairing code"
                description: "Enter this in the browser. It expires after ten minutes."
                Text {
                    text: controller.remoteCode || "—"
                    color: controller.theme.text
                    font.pixelSize: 24
                    font.bold: true
                    font.letterSpacing: 4
                }
            }
            FormRow {
                label: "Code"
                RowLayout {
                    spacing: 8
                    AppButton {
                        text: "New code"
                        onClicked: controller.rotateRemoteCode()
                    }
                    AppButton {
                        text: "Copy address"
                        enabled: controller.remoteRunning
                        onClicked: controller.copyToClipboard(controller.remoteUrl)
                    }
                }
            }
        }

        Card {
            heading: "Browser clients"
            hint: "Devices paired with the web interface. Revoking cuts them off immediately."
            Repeater {
                model: controller.remoteClients
                delegate: FormRow {
                    required property var modelData
                    label: modelData.name
                    AppButton {
                        text: "Revoke"
                        danger: true
                        onClicked: controller.revokeRemoteClient(modelData.id)
                    }
                }
            }
            Text {
                visible: controller.remoteClients.length === 0
                text: "No browser clients paired yet."
                color: controller.theme.textFaint
                font.pixelSize: 12
            }
        }

        Card {
            id: pairingCard
            heading: "Moonlight pairing"
            hint: "Your client shows the PIN. Type it here to approve it. The PIN must come from the client — Sunshine never knows it in advance."

            readonly property var request: controller.pairingRequests.length > 0
                                           ? controller.pairingRequests[0] : null

            // Requests arrive from the device, not from this window: re-read while the
            // page is on screen, or a waiting client stays invisible until a click.
            Timer {
                interval: 2000
                repeat: true
                running: pairingCard.visible
                onTriggered: controller.refreshSunshine()
            }

            FormRow {
                visible: pairingCard.request !== null
                label: pairingCard.request ? (pairingCard.request.name || "A client") + " is asking to pair" : ""
                description: pairingCard.request
                    ? pairingCard.request.address
                      + (pairingCard.request.link ? " · " + pairingCard.request.link : "")
                      + " — type the PIN shown on the device"
                    : ""
                RowLayout {
                    spacing: 8
                    TextField {
                        id: pinEntry
                        placeholderText: "PIN"
                        maximumLength: 9
                        selectByMouse: true
                        implicitWidth: 110
                        horizontalAlignment: TextInput.AlignHCenter
                        font.pixelSize: 18
                        font.letterSpacing: 3
                        enabled: pairingCard.request !== null
                        onAccepted: approveButton.clicked()
                    }
                    AppButton {
                        text: "New session"
                        enabled: pairingCard.request !== null
                        onClicked: {
                            var err = controller.clearPairingSession()
                            approvalNote.text = err === ""
                                ? "Old session dropped. Start the connection again on the device."
                                : err
                            approvalNote.color = err === "" ? controller.theme.good : controller.theme.bad
                        }
                    }
                    AppButton {
                        id: approveButton
                        text: "Approve"
                        enabled: pairingCard.request !== null && pinEntry.text.length >= 4
                        onClicked: {
                            var err = controller.submitPairingPin(pinEntry.text.trim(),
                                                                  pairingCard.request.name)
                            if (err === "") {
                                pinEntry.text = ""
                                approvalNote.text = "Approved. The client will connect on its own."
                                approvalNote.color = controller.theme.good
                            } else {
                                approvalNote.text = err
                                approvalNote.color = controller.theme.bad
                            }
                        }
                    }
                }
            }

            Text {
                id: approvalNote
                Layout.fillWidth: true
                visible: text !== ""
                color: controller.theme.textDim
                font.pixelSize: 12
                wrapMode: Text.WordWrap
            }

            FormRow {
                label: "Auto-pair over USB and hotspot"
                description: "Trust a Moonlight client that pairs over the cable or Sunbeam's own hotspot, no PIN. The first attempt shows a failure; tap the host again and it connects. Home Wi-Fi still needs the PIN."
                Toggle {
                    label: "Auto-pair over USB and hotspot"
                    checked: controller.autoPair
                    onToggled: function (value) { controller.setAutoPair(value) }
                }
            }

            FormRow {
                visible: pairingCard.request === null
                label: "No client is asking to pair"
                description: "Start the connection on the device; the request appears here within a second."
            }
        }

        Card {
            heading: "Known Moonlight clients"
            hint: "Clients Sunshine has accepted. Once paired, a client connects from any network without asking again."
            Repeater {
                model: controller.pairedClients
                delegate: Text {
                    required property var modelData
                    text: "• " + modelData
                    color: controller.theme.text
                    font.pixelSize: 13
                }
            }
            Text {
                visible: controller.pairedClients.length === 0
                text: "No clients recorded yet."
                color: controller.theme.textFaint
                font.pixelSize: 12
            }
        }

        Item { Layout.fillHeight: true }
    }
}
