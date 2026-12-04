import QtQuick

Item {
    id: toggle
    property bool checked: false
    property string label: ""
    signal toggled(bool value)

    function activate() {
        checked = !checked;
        toggled(checked);
    }

    implicitWidth: 44
    implicitHeight: 44
    activeFocusOnTab: true

    Accessible.role: Accessible.CheckBox
    Accessible.name: label !== "" ? label : "Toggle"
    Accessible.checkable: true
    Accessible.checked: checked

    Keys.onReturnPressed: toggle.activate()
    Keys.onSpacePressed: toggle.activate()

    // Focus ring sits outside the track so the switch keeps its compact shape.
    Rectangle {
        anchors.fill: parent
        radius: 10
        color: "transparent"
        border.color: controller.theme.accent
        border.width: toggle.activeFocus ? 2 : 0
    }

    Rectangle {
        id: track
        width: 44
        height: 24
        anchors.centerIn: parent
        radius: 12
        color: toggle.checked ? controller.theme.accent : controller.theme.surfaceAlt
        border.color: toggle.checked ? controller.theme.accent : controller.theme.borderStrong
        border.width: 1

        Rectangle {
            id: knob
            width: 18
            height: 18
            radius: 9
            y: 3
            x: toggle.checked ? parent.width - width - 3 : 3
            color: toggle.checked ? controller.theme.accentText : controller.theme.textDim
            Behavior on x { NumberAnimation { duration: 120; easing.type: Easing.OutCubic } }
        }
    }

    MouseArea {
        anchors.fill: parent
        cursorShape: Qt.PointingHandCursor
        onPressed: toggle.forceActiveFocus()
        onClicked: toggle.activate()
    }
}
