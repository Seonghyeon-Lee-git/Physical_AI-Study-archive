#include <cstdio>
#include "rclcpp/rclcpp.hpp"
#include "calculator/calculator.hpp"
#include "rcutils/cmdline_parser.h"

void print_help()
{
  printf("For calculator node:\n");
  printf("calculator [-h]\n");
  printf("options:\n");
  printf("-h : Print this help function.\n");
}

int main(int argc, char * argv[])
{
  if (rcutils_cli_option_exist(argv, argv + argc, "-h")) {
    print_help();
    return 0;
  }

  rclcpp::init(argc, argv);
  
  auto calculator = std::make_shared<Calculator>();
  
  rclcpp::spin(calculator);

  rclcpp::shutdown();

  return 0;
}