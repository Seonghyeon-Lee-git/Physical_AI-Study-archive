#include <cstdio>
#include <memory>
#include <string>

#include "checker/checker.hpp"
#include "rclcpp/rclcpp.hpp"
#include "rcutils/cmdline_parser.h"

static void print_help()
{
  printf("For checker node:\n");
  printf("checker [-h] [-g goal_total_sum]\n");
  printf("options:\n");
  printf("-h : Print this help function.\n");
  printf("-g : Target goal value of total sum (default: 50).\n");
}

int main(int argc, char * argv[])
{
  if (rcutils_cli_option_exist(argv, argv + argc, "-h")) {
    print_help();
    return 0;
  }

  rclcpp::init(argc, argv);

  float goal_total_sum = 50.0f;
  char * cli_option = rcutils_cli_get_option(argv, argv + argc, "-g");
  if (nullptr != cli_option) {
    goal_total_sum = std::stof(cli_option);
  }
  printf("goal_total_sum : %.2f\n", goal_total_sum);

  auto checker = std::make_shared<Checker>(goal_total_sum);
  rclcpp::spin(checker);

  rclcpp::shutdown();

  return 0;
}