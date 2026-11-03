"""Training-only feature selection; runtime vectors keep their original layout."""
import numpy as np
from spatial_clearance import REGIONS,FEATURE_COUNT


def gradient_columns():
    columns=[]
    for _,_,(width,height) in REGIONS:
        columns.extend([True]*((height//8-1)*(width//8-1)*36))
        columns.extend([False]*((width//4)*(height//4)))
    result=np.asarray(columns,dtype=bool)
    if result.shape!=(FEATURE_COUNT,):raise ValueError('Feature layout changed; review the gradient mask.')
    return result
