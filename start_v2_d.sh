#!/bin/bash
set -e
umask 077
cd -- "$(dirname -- "$0")"
export PYTHONDONTWRITEBYTECODE=1 ROBAN_F02_TRACE=1
port=${ROBAN_PORT:-18782}
source /opt/ros/noetic/setup.bash
source "$HOME/robot_ros_application/catkin_ws/devel/setup.bash"
if [[ -z "$ROBAN_TOKEN_D" ]]; then
  read -rsp '输入 C 分配的 D 令牌：' ROBAN_TOKEN_D
  echo
  export ROBAN_TOKEN_D
fi
exec python3 -B -u robot_strategy/scripts/d_team_agent.py --server "${ROBAN_SERVER:-http://127.0.0.1:$port}" --mode robot --bodyhub-session prepare --enable-person-gaze --gaze-backend hog320 --enable-card-alignment --nod-amplitude 13 --shake-amplitude 12 --answer-segment-seconds 0.8 --v2-session "$@"
