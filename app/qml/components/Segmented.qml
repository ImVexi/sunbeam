import QtQuick
import QtQuick.Layouts

Rectangle {
    id: segmented
    property var options: []
    property string value: ""
    signal picked(string value)

    implicitWidth: layout.implicitWidth + 8
    implicitHeight: 34
    radius: 8
    color: controller.theme.surfaceAlt
    border.color: controller.theme.border
    border.width: 1

    RowLayout {
        id: layout
        anchors.fill: parent
        anchors.margins: 3
        spacing: 3

        Repeater {
            model: segmented.options
            delegate: Rectangle {
                required property var modelData
                property bool active: segmented.value === modelData.key
                Layout.fillHeight: true
                implicitWidth: segmentLabel.implicitWidth + 22
                radius: 6
                color: active ? controller.theme.accent : "transparent"

                Text {
                    id: segmentLabel
                    anchors.centerIn: parent
                    text: modelData.label
                    color: parent.active ? controller.theme.accentText : controller.theme.textDim
                    font.pixelSize: 12
                    font.bold: parent.active
                }

                MouseArea {
                    anchors.fill: parent
                    cursorShape: Qt.PointingHandCursor
                    onClicked: segmented.picked(modelData.key)
                }
            }
        }
    }
}
