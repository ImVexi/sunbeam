import QtQuick
import QtQuick.Layouts

Rectangle {
    id: segmented
    property var options: []
    property string value: ""
    signal picked(string value)

    implicitWidth: layout.implicitWidth + 8
    implicitHeight: 48
    radius: 8
    color: controller.theme.surfaceAlt
    border.color: controller.theme.border
    border.width: 1

    Accessible.role: Accessible.Grouping
    Accessible.name: "Choice"

    RowLayout {
        id: layout
        anchors.fill: parent
        anchors.margins: 2
        spacing: 2

        Repeater {
            model: segmented.options
            delegate: Rectangle {
                required property var modelData
                property bool active: segmented.value === modelData.key
                Layout.fillHeight: true
                implicitWidth: segmentLabel.implicitWidth + 22
                radius: 6
                color: active ? controller.theme.accent : "transparent"
                activeFocusOnTab: true
                border.color: controller.theme.accent
                border.width: activeFocus ? 2 : 0

                Accessible.role: Accessible.RadioButton
                Accessible.name: modelData.label
                Accessible.checkable: true
                Accessible.checked: active

                Keys.onReturnPressed: segmented.picked(modelData.key)
                Keys.onSpacePressed: segmented.picked(modelData.key)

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
                    onPressed: parent.forceActiveFocus()
                    onClicked: segmented.picked(modelData.key)
                }
            }
        }
    }
}
