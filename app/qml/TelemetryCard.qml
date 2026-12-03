import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

/**
 * TelemetryCard: standalone QML component for displaying telemetry dashboard data.
 * 
 * This component displays a list of telemetry metrics with their values, units, and
 * health indicators. It is self-contained and does not reference a controller context
 * property; instead, it takes its data from properties declared here.
 * 
 * Properties:
 *   - model: list of objects with {label, value, unit, health, reason}
 *   - target: string describing the measurement target (e.g., "Link Quality")
 * 
 * Signals:
 *   - metricClicked(index): emitted when a metric is clicked
 */

Rectangle {
    id: card
    
    // Data properties: set these from outside
    property var model: []
    property string target: "Telemetry"
    
    // Visual constants (matches main application theme)
    readonly property color cardBg: "#1d2026"
    readonly property color cardEdge: "#2b3038"
    readonly property color dim: "#8b93a1"
    readonly property color accent: "#7aa2f7"
    readonly property color okHealth: "#7ee2a8"      // green
    readonly property color warnHealth: "#fbb64b"    // yellow/orange
    readonly property color badHealth: "#e08a9a"     // red/pink
    readonly property color textMain: "#dbe2ee"
    
    // Layout
    Layout.fillWidth: true
    implicitHeight: header.implicitHeight + scrollArea.implicitHeight + 40
    radius: 12
    color: cardBg
    border.color: cardEdge
    border.width: 1
    
    // Signals
    signal metricClicked(int index)
    
    // Header
    RowLayout {
        id: header
        anchors.left: parent.left
        anchors.top: parent.top
        anchors.right: parent.right
        anchors.margins: 16
        spacing: 8
        
        Text {
            text: card.target.toUpperCase()
            color: dim
            font.pixelSize: 13
            font.letterSpacing: 1
            Layout.fillWidth: true
        }
        
        // Health summary indicator
        Rectangle {
            implicitWidth: healthText.implicitWidth + 12
            implicitHeight: 24
            radius: 4
            color: {
                // Determine overall health from model
                let hasB = model.some(m => m && m.health === "bad")
                let hasW = model.some(m => m && m.health === "warn")
                if (hasB) return card.badHealth
                if (hasW) return card.warnHealth
                return card.okHealth
            }
            
            Text {
                id: healthText
                anchors.centerIn: parent
                text: {
                    let hasB = model.some(m => m && m.health === "bad")
                    let hasW = model.some(m => m && m.health === "warn")
                    if (hasB) return "BAD"
                    if (hasW) return "WARN"
                    return "OK"
                }
                color: "#0f1115"
                font.pixelSize: 11
                font.bold: true
            }
        }
    }
    
    // Scrollable metric list
    ScrollView {
        id: scrollArea
        anchors.left: parent.left
        anchors.right: parent.right
        anchors.top: header.bottom
        anchors.margins: 16
        anchors.leftMargin: 16
        anchors.rightMargin: 16
        height: Math.min(implicitHeight, 400)
        contentWidth: availableWidth
        ScrollBar.vertical.policy: ScrollBar.AsNeeded
        
        Column {
            width: scrollArea.availableWidth
            spacing: 8
            
            Repeater {
                id: repeater
                model: card.model.length
                delegate: metricRow
            }
            
            Component {
                id: metricRow
                
                Rectangle {
                    width: repeater.width
                    implicitHeight: metricLayout.implicitHeight + 12
                    radius: 6
                    color: "#191c22"
                    border.color: {
                        let m = card.model[index]
                        if (!m) return "#2b3038"
                        switch (m.health) {
                            case "bad": return card.badHealth
                            case "warn": return card.warnHealth
                            default: return "#2b3038"
                        }
                    }
                    border.width: 1
                    
                    MouseArea {
                        anchors.fill: parent
                        onClicked: card.metricClicked(index)
                    }
                    
                    ColumnLayout {
                        id: metricLayout
                        anchors.fill: parent
                        anchors.margins: 10
                        spacing: 4
                        
                        // Label and value row
                        RowLayout {
                            Layout.fillWidth: true
                            spacing: 8
                            
                            Text {
                                text: {
                                    let m = card.model[index]
                                    return m ? m.label : "—"
                                }
                                color: card.textMain
                                font.pixelSize: 13
                                font.family: "Monospace"
                                Layout.fillWidth: true
                            }
                            
                            RowLayout {
                                spacing: 4
                                
                                Text {
                                    text: {
                                        let m = card.model[index]
                                        return m ? String(m.value !== null ? m.value : "unavailable") : "—"
                                    }
                                    color: {
                                        let m = card.model[index]
                                        if (!m) return dim
                                        return m.health === "bad" ? card.badHealth :
                                               m.health === "warn" ? card.warnHealth :
                                               card.textMain
                                    }
                                    font.pixelSize: 13
                                    font.family: "Monospace"
                                    font.bold: true
                                }
                                
                                Text {
                                    text: {
                                        let m = card.model[index]
                                        return m && m.unit ? m.unit : ""
                                    }
                                    color: dim
                                    font.pixelSize: 11
                                    font.family: "Monospace"
                                }
                            }
                        }
                        
                        // Reason (if present)
                        Text {
                            text: {
                                let m = card.model[index]
                                return m && m.reason ? m.reason : ""
                            }
                            color: dim
                            font.pixelSize: 11
                            font.family: "Monospace"
                            Layout.fillWidth: true
                            wrapMode: Text.Wrap
                            visible: text.length > 0
                        }
                    }
                }
            }
        }
    }
}
