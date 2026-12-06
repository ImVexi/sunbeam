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
