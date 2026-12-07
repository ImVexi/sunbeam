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
            title: "Display"
            subtitle: "Choose what the Client sees, and how the Host desktop is arranged."
        }

        Card {
            heading: "Second device"
            hint: "Give a second device (a phone next to the iPad) its own extra screen beside the laptop, instead of mirroring the first one."
            FormRow {
                label: "Separate screen for a second device"
                Toggle {
                    label: "Separate screen for a second device"
                    checked: controller.secondDevice.on
                    enabled: !controller.secondDevice.busy
                    onToggled: function (value) {
                        controller.setSecondDevice(value)
                        checked = Qt.binding(function () { return controller.secondDevice.on })
                    }
                }
            }
            Text {
                Layout.fillWidth: true
                text: controller.secondDevice.status
                color: controller.secondDevice.state === "error" || controller.secondDevice.state === "error-off"
                       ? controller.theme.bad : controller.theme.text
                font.pixelSize: 13
                font.bold: true
                wrapMode: Text.WordWrap
                textFormat: Text.PlainText
                Accessible.role: Accessible.StaticText
                Accessible.name: text
            }
            FormRow {
                visible: controller.secondDevice.name !== ""
                label: "Pick this host in Moonlight"
                description: "On the second device. It may first show as \"<host> #2\" until Moonlight reads its name. Or add it by address, below."
                Text {
                    text: controller.secondDevice.name
                    color: controller.theme.text
                    font.pixelSize: 15
                    font.bold: true
                    textFormat: Text.PlainText
                }
            }
            FormRow {
                visible: controller.secondDevice.name !== ""
                label: "Address"
                Column {
                    spacing: 2
                    Repeater {
                        model: controller.secondDevice.addresses
                        delegate: Text {
                            required property var modelData
                            text: modelData
                            color: controller.theme.text
                            font.pixelSize: 13
                            textFormat: Text.PlainText
                        }
                    }
                }
            }
            FormRow {
                visible: controller.secondDevice.name !== ""
                label: "Connected device"
                Text {
                    text: controller.secondDevice.client !== "" ? controller.secondDevice.client : "none yet"
                    color: controller.theme.text
                    font.pixelSize: 13
                    textFormat: Text.PlainText
                }
            }
            FormRow {
                visible: controller.secondDevice.name !== ""
                label: "Where its screen sits"
                description: "Left and above need the laptop screen to move out of the corner. This desktop will not move it, so those two are refused and the display stays on the right."
                Segmented {
                    value: controller.secondDevice.position
                    options: [
                        { key: "right", label: "Right" },
                        { key: "left", label: "Left" },
                        { key: "above", label: "Above" }
                    ]
                    onPicked: controller.setSecondDevicePosition(value)
                }
            }
            Text {
                Layout.fillWidth: true
                visible: controller.displayNote !== ""
                text: controller.displayNote === "" ? "" : "Not moved: " + controller.displayNote
                color: controller.theme.bad
                font.pixelSize: 13
                wrapMode: Text.WordWrap
                textFormat: Text.PlainText
                Accessible.role: Accessible.StaticText
                Accessible.name: text
            }
            FormRow {
                visible: controller.secondDevice.pair_waiting
                label: "Pairing request"
                description: controller.secondDevice.pair_text
                RowLayout {
                    spacing: 8
                    TextField {
                        id: secondPin
                        visible: !controller.secondDevice.pin_known
                        implicitWidth: 140
                        implicitHeight: 44
                        placeholderText: "PIN on the device"
                        inputMethodHints: Qt.ImhDigitsOnly
                        maximumLength: 9
                        Accessible.name: "PIN shown on the second device"
                    }
                    AppButton {
                        text: "Approve"
                        primary: true
                        onClicked: { controller.approveSecondDevice(secondPin.text); secondPin.text = "" }
                    }
                }
            }
        }

        Card {
            heading: "Mode"
            hint: "Client only switches the Host panel off and streams a virtual display. Extended keeps the Host in use and adds the Client beside it."
            FormRow {
                label: "Mode"
                Segmented {
                    value: controller.displayMode
                    options: [
                        { key: "only", label: "Client only" },
                        { key: "extended", label: "Extended" },
                        { key: "idle", label: "Idle" }
                    ]
                    onPicked: controller.setDisplayMode(value)
                }
            }
        }

        Card {
            heading: "Virtual display"
            FormRow {
                label: "Target output"
                description: "Which connector the virtual display is placed on."
                ComboBox {
                    id: targetBox
                    implicitWidth: 220
                    // The model is a list of records; without roles a ComboBox renders the
                    // objects themselves and the list reads "[object Object]".
                    textRole: "label"
                    valueRole: "name"
                    model: controller.displayTargets
                    Component.onCompleted: syncSelection()
                    Connections {
                        target: controller
                        function onDisplayModeChanged() { targetBox.syncSelection() }
                    }
                    function syncSelection() {
                        var wanted = controller.displayTarget;
                        for (var i = 0; i < count; i++) {
                            if (model[i] && model[i].name === wanted) { currentIndex = i; return; }
                        }
                        currentIndex = count > 0 ? 0 : -1;
                    }
                    onActivated: controller.setDisplayTarget(currentValue)
                }
            }
            FormRow {
                label: "Resolution"
                description: "Match this Client lets the Client choose its own size."
                ComboBox {
                    implicitWidth: 220
                    model: controller.resolutions
                    Component.onCompleted: {
                        var i = model.indexOf(controller.resolution)
                        currentIndex = i >= 0 ? i : 0
                    }
                    onActivated: controller.setResolution(currentText)
                }
            }
        }

        Card {
            heading: "Device profile"
            hint: "Layout and touch assumptions for the client currently connected."
            FormRow {
                label: "Profile"
                Text {
                    text: controller.profileDisplayName || "Unknown Client"
                    color: controller.theme.text
                    font.pixelSize: 13
                }
            }
            FormRow {
                label: "Minimum touch target"
                Text {
                    text: controller.profileMinTargetPx + " px"
                    color: controller.theme.text
                    font.pixelSize: 13
                }
            }
        }

        Item { Layout.fillHeight: true }
    }
}
