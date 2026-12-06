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
            subtitle: "Gestures and touch ergonomics for the connected Client."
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

        Item { Layout.fillHeight: true }
    }
}
