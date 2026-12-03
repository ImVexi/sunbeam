import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import ".."
import "../components"

Item {
    id: page
    implicitHeight: contentColumn.implicitHeight + 56
    implicitWidth: 720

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
            title: "Streaming"
            subtitle: "Encoder, input and the settings Sunshine reads at start."
            AppButton {
                text: "Restart Sunshine"
                onClicked: controller.restartSunshine()
            }
        }

        Text {
            text: "Changes are saved to sunshine.conf and take effect after a restart."
            color: controller.theme.textDim
            font.pixelSize: 12
        }

        Card {
            heading: "Encoder"
            hint: "Codec, quality and capture backend."
            Repeater {
                model: page.rowsFor("encoder")
                delegate: SunField {
                    required property var modelData
                    field: modelData
                }
            }
        }

        Card {
            heading: "Input and controller"
            hint: "Virtual gamepad presented to the desktop, and pen/touch forwarding."
            Repeater {
                model: page.rowsFor("input")
                delegate: SunField {
                    required property var modelData
                    field: modelData
                }
            }
        }

        Card {
            heading: "Output"
            Repeater {
                model: page.rowsFor("display")
                delegate: SunField {
                    required property var modelData
                    field: modelData
                }
            }
        }

        Item { Layout.fillHeight: true }
    }
}
