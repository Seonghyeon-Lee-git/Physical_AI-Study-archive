import rclpy
from rclpy.node import Node
from rclpy.qos import QoSProfile
from std_msgs.msg import String


class HelloworldPublisher(Node):
    def __init__(self):
        super().__init__('helloworld_publisher')    # 노드 이름
        qos_profile = QoSProfile(depth = 10)        # buffer에 가장 최근 메시지 10개까지 저장
        self.helloworld_publisher = self.create_publisher(String, 'helloworld', qos_profile)    # string: Publisher가 보낼 메시지 타입, helloworld는 토픽 이름
                                                            # create_publisher()는 rclpy 라이브러리의 Node 클래스 안에 정의된 메소드임.
        self.timer = self.create_timer(1, self.publish_helloworld_msg)  # 1초마다 지정한 callback 함수를 호출해달라고 등록만 함.
        self.count = 0  # callback 함수에서 사용되는 count값

    def publish_helloworld_msg(self):
        msg = String()
        msg.data = 'Hello World: {0}'.format(self.count)
        self.helloworld_publisher.publish(msg)
        self.get_logger().info('Published message: {0}'.format(msg.data))   # console 창에 출력
        self.count += 1


def main(args=None):
    rclpy.init(args=args)   # 초기화
    node = HelloworldPublisher()    # 노드 생성
    try:
        rclpy.spin(node)    # spin은 노드를 계속 돌리면서, 들어오는 이벤트에 맞는 callback 함수를 실행해 주는 무한 루프임
    except KeyboardInterrupt:
        node.get_logger().info('Keyboard Interrupt (SIGITY)')
    finally:
        node.destroy_node()
        rclpy.shutdown()


if __name__ == '__main__':
    main()