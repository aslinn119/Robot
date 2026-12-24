"""只读取共享配置；不保存令牌，不输出私密配置内容。"""
import json

DEFAULTS = dict(protocol_version='1.0', module='B', token_env='ROBAN_TOKEN_B',
                base_url='http://127.0.0.1:8780', connect_timeout_ms=2000,
                read_timeout_ms=5000, camera_topic='/camera/color/image_raw',
                dictionary='DICT_4X4_50', min_consistent_frames=3,
                min_marker_side_px=25)


def load_config(path=None):
    config = DEFAULTS.copy()
    if path:
        with open(path, encoding='utf-8-sig') as stream:
            config.update(json.load(stream))
    if (config['protocol_version'] != '1.0' or config['module'] != 'B'
            or config['token_env'] != 'ROBAN_TOKEN_B'
            or config['dictionary'] != 'DICT_4X4_50'):
        raise ValueError('需要 B 模块 v1.0 配置及固定字典')
    if config['camera_topic'] not in ('/camera/color/image_raw', '/chin_camera/image'):
        raise ValueError('不支持的相机话题')
    for key in ('connect_timeout_ms', 'read_timeout_ms', 'min_consistent_frames', 'min_marker_side_px'):
        if type(config[key]) is not int or config[key] <= 0:
            raise ValueError('无效配置字段: ' + key)
    if 'id_to_value' in config:
        if config['id_to_value'] != {str(i): i+1 for i in range(10)}:
            raise ValueError('共享映射与固定卡牌不一致')
    return config
