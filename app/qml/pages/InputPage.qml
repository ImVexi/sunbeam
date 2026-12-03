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
            title: "Input"
            subtitle: "Gestures and touch ergonomics for the connected device."
        }

        Card {
            heading: "Gestures"
            hint: "Zones owned by iOS never deliver events, so bindings there are refused."
            Repeater {
                model: controller.gestureBindings
                delegate: FormRow {
                    required property var modelData
                    label: modelData.zone
                    description: modelData.fingers + " finger" + (modelData.fingers > 1 ? "s" : "") + " · " + modelData.action
                    StatusPill {
                        label: modelData.safe === false ? "RESERVED" : "OK"
                        tone: modelData.safe === false ? controller.theme.warn : controller.theme.good
                    }
                }
            }
            Text {
                visible: controller.gestureBindings.length === 0
                text: "No bindings configured."
                color: controller.theme.textFaint
                font.pixelSize: 12
            }
        }

        Card {
            heading: "Touch ergonomics"
            FormRow {
                label: "Large touch targets"
                description: "Raise the minimum control size for finger input."
                Toggle {
                    checked: controller.profileToggles.large_targets === true
                    onToggled: function (value) { controller.setToggle("large_targets", value) }
                }
            }
            FormRow {
                label: "Shaded corners"
                description: "Keep controls clear of the rounded corners iOS reserves."
                Toggle {
                    checked: controller.profileToggles.shaded_corners === true
                    onToggled: function (value) { controller.setToggle("shaded_corners", value) }
                }
            }
            FormRow {
                label: "Floating control bar"
                description: "On-screen shortcut strip while streaming."
                Toggle {
                    checked: controller.profileToggles.floating_button === true
                    onToggled: function (value) { controller.setToggle("floating_button", value) }
                }
            }
        }

        Item { Layout.fillHeight: true }
    }
}
