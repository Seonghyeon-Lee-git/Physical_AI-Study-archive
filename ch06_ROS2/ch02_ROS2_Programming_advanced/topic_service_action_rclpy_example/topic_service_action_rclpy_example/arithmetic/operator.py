import rclpy
from rclpy.node import Node
from msg_srv_action_interface_example.srv import ArithmeticOperator
import random


class Operator(Node):
    def __init__(self):
        super().__init__('operator')
        self.arithmetic_service_client = self.create_client(
            ArithmeticOperator, 'arithmetic_operator')
        while not self.arithmetic_service_client.wait_for_service(timeout_sec=0.1):
            self.get_logger().warning('Arithmetic operator server is not available.')

    def send_request(self):
        service_request = ArithmeticOperator.Request()
        service_request.arithmetic_operator = random.randint(1, 4)
        futures = self.arithmetic_service_client.call_async(service_request)
        return futures

def main(args=None):
    rclpy.init(args=args)
    operator = Operator()
    future = operator.send_request()
    user_trigger = True
    while rclpy.ok():
        if user_trigger is True:
            rclpy.spin_once(operator)
            if future.done():
                service_response = future.result()
                operator.get_logger().info(f'Result: {service_response.arithmetic_result}')
                user_trigger = False  # 다음 루프에서 else(Enter 대기)로 넘어가게 함
        else:
            input('Press Enter for next service call')
            future = operator.send_request()
            user_trigger = True  # 다시 응답을 기다리도록 전환



if __name__ == '__main__':
    main()