// PlunderGear splash (KSplash): Storm, a ship's wheel turning in a breathing mint glow, a glowing mint progress bar
// - PlunderGear, Desktop > Look. ksplash sets `stage` (1..6) as Plasma starts.
import QtQuick

Rectangle {
    id: root
    color: "#071a1b"
    property int stage

    onStageChanged: {
        if (stage == 2) {
            introAnimation.running = true
        }
    }

    Image {
        anchors.fill: parent
        source: "images/storm.jpg"
        fillMode: Image.PreserveAspectCrop
        sourceSize.height: Math.max(root.height, 1080)
        asynchronous: false
    }

    Item {
        id: content
        anchors.fill: parent
        opacity: 0

        Image {
            id: glow
            source: "images/glow.png"
            width: logo.width * 1.7
            height: width
            anchors.centerIn: logo
            SequentialAnimation on opacity {
                loops: Animation.Infinite
                NumberAnimation { from: 0.7; to: 1.0; duration: 1600; easing.type: Easing.InOutSine }
                NumberAnimation { from: 1.0; to: 0.7; duration: 1600; easing.type: Easing.InOutSine }
            }
        }
        Image {
            id: logo
            source: "images/wheel.png"
            width: Math.round(root.height * 0.20)
            height: width
            sourceSize.width: width
            sourceSize.height: height
            smooth: true
            x: Math.round((root.width - width) / 2)
            y: Math.round(root.height * 0.44 - height / 2)
            RotationAnimator on rotation {
                from: 0; to: 360; duration: 9000; loops: Animation.Infinite
            }
        }
        Rectangle {
            id: track
            width: Math.round(Math.min(root.width * 0.28, root.height * 0.5))
            height: Math.max(6, Math.round(root.height * 0.009))
            radius: height / 2
            x: Math.round((root.width - width) / 2)
            y: Math.round(logo.y + logo.height + root.height * 0.05)
            color: "#cc071a1b"
            border.color: "#7322d3ac"
            border.width: 1
            // the glowing mint bar, like PlunderHub's scrollbar: a soft halo + the gradient pill
            Rectangle {
                id: halo
                anchors.verticalCenter: parent.verticalCenter
                x: -height / 3
                height: parent.height * 2.6
                width: bar.width + height * 2 / 3
                radius: height / 2
                color: "#3322d3ac"
            }
            Rectangle {
                id: bar
                height: parent.height
                radius: height / 2
                width: Math.max(height, parent.width * Math.min(1, root.stage / 6))
                gradient: Gradient {
                    GradientStop { position: 0.0; color: "#5ff0cf" }
                    GradientStop { position: 1.0; color: "#22d3ac" }
                }
                Behavior on width { NumberAnimation { duration: 400; easing.type: Easing.OutQuad } }
            }
        }
    }

    OpacityAnimator {
        id: introAnimation
        running: false
        target: content
        from: 0
        to: 1
        duration: 600
        easing.type: Easing.InOutQuad
    }
}
