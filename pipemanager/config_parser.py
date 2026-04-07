"""
@name: 
@description:                  

@author: Christopher Brittin   
@email: "cabrittin"+ <at>+ "gmail"+ "."+ "com"
@date: 
"""
import os
from configparser import ConfigParser,ExtendedInterpolation

def config(ini:str,imaging_type:str):
    cfg = ConfigParser(interpolation=ExtendedInterpolation())
    cfg.read(ini)
    return cfg[imaging_type]

def path_model_detection(cfg:dict):
    return cfg['model_path_detection']

def path_model_stage(cfg:dict):
    return [cfg['model_path_stage_resnet_checkpoint'],cfg['model_path_stage_resnet1d_checkpoint']]

def path_model_hatch(cfg:dict):
    return cfg['model_path_hatch']

def detection_threshold(cfg:dict):
    return float(cfg['detection_threshold'])

def roi_dims(cfg:dict):
    dx = int(cfg['roi_x'])
    dy = int(cfg['roi_y'])
    return (dx,dy)

def burst_size(cfg: dict) -> int:
    return int(cfg['num_frames_per_burst'])

def motility_fit_params(ini: str) -> dict:
    """Load motility-fit hyper-parameters from the ``[motility_fit]`` config section.

    Returns
    -------
    dict with keys:
        dt          – minutes per P-array frame
        fold_time   – reference fold time (minutes)
        cpt_thresh  – minimum time (minutes) for a valid critical point
        trange      – [t_min, t_max] fitting window range in minutes
        plot_trange – [t_min, t_max] plot display range in minutes
    """
    cfg = config(ini, 'motility_fit')
    return {
        'dt':          float(cfg['minutes_between_bursts']),
        'fold_time':   int(cfg['fold_time_min']),
        'cpt_thresh':  int(cfg['cpt_thresh_min']),
        'trange':      list(map(int, cfg['fit_time_range'].split(','))),
        'plot_trange': list(map(int, cfg['plot_time_range'].split(','))),
    }


