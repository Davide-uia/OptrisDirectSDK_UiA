#! /usr/bin/env python3
# imports by Optris
from ctypes.util import find_library
import numpy as np
import ctypes as ct
import cv2
import os
import time

# imports by me
import threading
import scipy.io as sio
import numpy as np
from datetime import datetime
import os

import matplotlib.pyplot as plt
import cv2
from matplotlib.widgets import RectangleSelector
import math



## GLOABAL VARIABLES DECLARATION ##
sampling_period = 30  #[s] 60
showing_frequency = sampling_period*2  #[s]
showing_time = time.time()
warmup_time = 10*60  #[s]
do_warmup = False


## FUNCTIONS DEFINITION ##
# Define EvoIRFrameMetadata structure for additional frame infos
class EvoIRFrameMetadata(ct.Structure):
     _fields_ = [("counter", ct.c_uint),
                 ("counterHW", ct.c_uint),
                 ("timestamp", ct.c_longlong),
                 ("timestampMedia", ct.c_longlong),
                 ("flagState", ct.c_int),
                 ("tempChip", ct.c_float),
                 ("tempFlag", ct.c_float),
                 ("tempBox", ct.c_float),
                 ]

def convert (value):
    value = value / 10. - 100
    value = round(value, 3)
    return value


def line_select_callback(eclick, erelease):
    # function to call when the rectangle is drawn
    global x1, y1, x2, y2
    x1, y1 = int(eclick.xdata), int(eclick.ydata)
    x2, y2 = math.ceil(erelease.xdata), math.ceil(erelease.ydata)


def draw_test_area(libir_object, libir_library, thermal_matrix, thermal_image, acquisition_varaibles):
    # Take one acquisition
    libir_object = libir_library.evo_irimager_get_thermal_palette_image_metadata(*acquisition_varaibles)
    # Load the image
    #image = cv2.imread('thermal_image.tiff')

    # Convert the image from BGR to RGB
    #image = cv2.cvtColor(image, cv2.COLOR_BGR2RGB)

    image = thermal_image

    #cv2.imshow('image', np_img.reshape(palette_height.value, palette_width.value, 3)[:, :, ::-1])

    # Create a new figure and show the image
    fig, ax = plt.subplots()
    ax.imshow(image.reshape(acquisition_varaibles[1].value, acquisition_varaibles[0].value, 3)[:, :, ::-1])

    # Create the rectangle selector
    rs = RectangleSelector(ax, line_select_callback,
                           useblit=True,
                           button=[1, 3],  # don't use middle button
                           minspanx=5, minspany=5,
                           spancoords='pixels',
                           interactive=True)

    plt.show()

    # Print the coordinates of the rectangle
    # print(f"Coordinates of the rectangle: ({x1}, {y1}), ({x2}, {y2})")

    return [x1, y1, x2, y2]


def camera_main (trigger, set_area_event, output_data, matrices):

    global sampling_period
    global showing_time
    global showing_frequency
    global warmup_time

    # Set the output data for saving
    max_temp = ["Max temp [°C]"]
    mean_temp = ["Mean temp [°C]"]
    max_temp_absolute = ["Max abs temp [°C]"]
    #matrices = []
    matrices_time = ["Time [s]"]
    output_data += [matrices_time, max_temp, mean_temp, max_temp_absolute]

    # find absolute path of the package folder library (libirimager.dll)
    package_location = os.path.dirname( os.path.abspath(__file__) )
    print("library_location is:" + str(package_location) )
    library_path = os.path.join(package_location, 'libirimager.dll')
    # print("library_path is:" + str(library_path))

    # load library
    if os.name == 'nt':
            # windows:
            libir = ct.CDLL(library_path) #'.\\libirimager.dll')
    else:
            # linux:
            libir = ct.cdll.LoadLibrary(ct.util.find_library("irdirectsdk"))

    # initialize variables for python environment
    pathFormat = package_location.encode() + b'.'
    pathLog = package_location.encode() + b'.\logs\logfilename'
    pathXml = package_location.encode() + b'.\generic.xml'

    # result of the modification
    print(f"Modified values: {pathFormat}, {pathLog}, {pathXml}")

    palette_width, palette_height = ct.c_int(), ct.c_int()
    thermal_width, thermal_height = ct.c_int(), ct.c_int()
    serial = ct.c_ulong()

    # init EvoIRFrameMetadata structure
    metadata = EvoIRFrameMetadata()

    # init lib
    ret = libir.evo_irimager_usb_init(pathXml, pathFormat, pathLog)

    # check if initialization happened correctly
    if ret != 0:
        print('Error on thermal camera initialization (error code ' + str(ret) + ').')

    # get thermal image size
    libir.evo_irimager_get_thermal_image_size(ct.byref(thermal_width), ct.byref(thermal_height))

    # init thermal data container (matrix), and its pointer
    np_thermal = np.zeros([thermal_width.value * thermal_height.value], dtype=np.uint16)
    npThermalPointer = np_thermal.ctypes.data_as(ct.POINTER(ct.c_ushort))

    # get palette image size, width is different to thermal image width due to stride alignment!
    libir.evo_irimager_get_palette_image_size(ct.byref(palette_width), ct.byref(palette_height))

    # init image container and its pointer
    np_img = np.zeros([palette_width.value * palette_height.value * 3], dtype=np.uint8)
    npImagePointer = np_img.ctypes.data_as(ct.POINTER(ct.c_ubyte))

    # get timestamp for the image. metadata.timestamp() will show faulty values under Windows
    # as it uses directShow() which is now outdated. Still works fine with Linux based OS.
    # Alternative, CounterHW can be used to get the HW Counter from the camera directly.
    # (n)HZ = 1Sec -> (n) CounterHW = 1Sec
    time_stamp = metadata.counterHW
    show_time_stamp = False

    # wait for "transient" to end
    time.sleep(1)

    # gather variables for data acquisition
    arguments = [thermal_width, thermal_height, npThermalPointer,palette_width, palette_height, npImagePointer,
                 ct.byref(metadata)]

    # select the area under test
    coordinates = []  # Area under test coordinates
    coordinates.extend( draw_test_area(ret, libir, np_thermal, np_img, arguments) )

    # wait for camera to warm-up
    if do_warmup:
        print(f"Area coordinates set. Waiting for camera warm up time ({warmup_time/60} minutes)...")
        time.sleep(warmup_time)
    
    set_area_event.set()

    # wait the main thread to give the signal
    trigger.wait()

    time_start = time.time()

    # capture and display image till q is pressed
    while trigger.is_set():

        # get thermal and palette image with metadata (data acquisition)
        ret = libir.evo_irimager_get_thermal_palette_image_metadata(thermal_width, thermal_height, npThermalPointer,
                                                                    palette_width, palette_height, npImagePointer,
                                                                    ct.byref(metadata))

        # get time of the sample
        time_sample = round(time.time() - time_start)

        # error checking
        if ret != 0:
                print('error on evo_irimager_get_thermal_palette_image ' + str(ret))
                continue

        if show_time_stamp:
            time_stamp = metadata.counterHW
            print('Counter HW:' + str(time_stamp) + '| Time in seconds: ' + str(time_sample))

        # get target area
        target_area = np_thermal.copy().reshape(thermal_height.value, thermal_width.value)[ coordinates[1]:coordinates[3]+1, coordinates[0]:coordinates[2]+1 ]

        # calculate total mean and max values
        mean_temp.append( convert(target_area.mean()) )
        max_temp.append( convert(target_area.max()) )
        max_temp_absolute.append( convert(np_thermal.max()) )

        # display palette image
        cv2.imshow('image',np_img.reshape(palette_height.value, palette_width.value, 3)[:,:,::-1])

        # refresh the image windows
        cv2.waitKey(1)

        # append new data
        matrices.append( np_thermal.copy().reshape(thermal_height.value, thermal_width.value)
                         [ coordinates[1]:coordinates[3]+1, coordinates[0]:coordinates[2]+1 ] )
        matrices_time.append( time_sample )

        # show data in the terminal
        if time.time() >= showing_time: 
            print( 'Camera - Time [h]: ' + str(time_sample/3600) + ' | mean temp: ' + str(mean_temp[-1]) + '| max temp: ' + str(max_temp[-1]) )
            showing_time += showing_frequency

        # wait the sampling time period
        if (time.time() - (time_start + time_sample) < sampling_period):
            time.sleep( sampling_period - (time.time() - (time_start + time_sample) ) )

    # clean shutdown
    libir.evo_irimager_terminate()
    print("\n-> Monitoring ended (thermal camera).")


if __name__ == '__main__':

    print ("OptrisDirectSDK package test.")

    # initializa variables
    max = []
    min = []
    matrix_list = []
    time_log = []
    test_start_event = threading.Event()
    area_selection_event = threading.Event()
    seconds_test = 20

    # start thread
    thread = threading.Thread(target=camera_main, args=(test_start_event, area_selection_event, max, min, matrix_list, time_log))
    thread.start()

    # wait for area to be selected
    area_selection_event.wait()

    # execute the camera
    test_start_event.set()
    print("Event set, sleep.")
    time.sleep(seconds_test)
    print("End sleep.")
    test_start_event.clear()
    thread.join()

    # # Save matrices
    # test_path = save_path + fr"\matrices_{sampling_period}s_period_{seconds_test}s_test"
    # np.savez(test_path + ".npz", *matrix_list)
    # array = np.array(matrix_list)
    # sio.savemat(test_path + ".mat", {'matrices': array})
    # print ("Matrices saved.")


#________________________________
## IMPROVEMENTS TO BE DONE: ##

# get the control over the areas to monitor
# create a mechanism to save and export the matrix easily
