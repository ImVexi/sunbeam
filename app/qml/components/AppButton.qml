import QtQuick
import QtQuick.Controls

Button {
    id: button
    property bool primary: false
    property bool danger: false

    implicitHeight: 44
    implicitWidth: Math.max(88, label.implicitWidth + 32)
    padding: 0
    enabled: true
    activeFocusOnTab: true

    Accessible.role: Accessible.Button
    Accessible.name: button.text

    contentItem: Text {
        id: label
        text: button.text
        color: {
            if (!button.enabled) return controller.theme.textFaint;
            if (button.primary) return controller.theme.accentText;
            if (button.danger) return controller.theme.bad;
            return controller.theme.text;
        }
        font.pixelSize: 13
        font.bold: button.primary
        horizontalAlignment: Text.AlignHCenter
        verticalAlignment: Text.AlignVCenter
    }

    background: Rectangle {
        radius: 8
        color: {
            if (button.primary) return controller.theme.accent;
            if (button.pressed) return controller.theme.surfaceHover;
            return controller.theme.surfaceAlt;
        }
        border.color: button.activeFocus ? controller.theme.accent
            : button.primary ? controller.theme.accent : controller.theme.border
        border.width: button.activeFocus ? 2 : 1
    }
}
