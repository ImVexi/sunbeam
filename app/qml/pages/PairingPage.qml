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
            subtitle: "Register Moonlight Clients, and Clients that use the web panel."
        }

        Card {
            heading: "Web panel"
            hint: "This address stays the same whether the Host is on Wi-Fi, ethernet, or hosting its own hotspot."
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
                description: "Use these if a Client cannot resolve the name above."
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
                label: "QR"
                visible: !!controller.remoteQr
                description: "Point a phone camera here to open the panel with the code filled in. Typing the code still works."
                Image {
                    source: controller.remoteQr ? "data:image/svg+xml;utf8," + encodeURIComponent(controller.remoteQr) : ""
                    sourceSize.width: 132
                    sourceSize.height: 132
                    fillMode: Image.PreserveAspectFit
                }
            }
            FormRow {
                label: "Code"
                description: "Copy is available once the web panel is running; the address above says why when it is not."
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
            heading: "Browser Clients"
            hint: "Clients paired with the web panel. Revoking cuts them off immediately."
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
                text: "No browser Clients paired yet."
                color: controller.theme.textFaint
                font.pixelSize: 12
            }
        }

        Card {
            id: pairingCard
            heading: "Moonlight pairing"
            hint: "The Client shows the pairing code. Type it here to approve. The code comes from the Client — Sunshine never knows it in advance."

            readonly property var request: controller.pairingRequests.length > 0
                                           ? controller.pairingRequests[0] : null

            FormRow {
                visible: pairingCard.request !== null
                label: pairingCard.request ? (pairingCard.request.name || "A Client") + " is asking to pair" : ""
                description: pairingCard.request
                    ? pairingCard.request.address
                      + (pairingCard.request.link ? " · " + pairingCard.request.link : "")
                      + " — type the pairing code shown on the Client"
                    : ""
                RowLayout {
                    spacing: 8
                    TextField {
                        id: pinEntry
                        placeholderText: "Pairing code"
                        maximumLength: 9
                        selectByMouse: true
                        implicitWidth: 130
                        implicitHeight: 44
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
                                ? "Old session dropped. Start the connection again on the Client."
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
                visible: pairingCard.request === null
                label: "No Client is asking to pair"
                description: "Start the connection on the Client; the request appears here on its own within a few seconds."
            }
        }

        Card {
            heading: "Known Moonlight Clients"
            hint: "Clients Sunshine has accepted. Once paired, a Client connects from any network without asking again."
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
                text: "No Clients recorded yet."
                color: controller.theme.textFaint
                font.pixelSize: 12
            }
        }

        Item { Layout.fillHeight: true }
    }
}
