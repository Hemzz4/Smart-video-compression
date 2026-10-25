import subprocess
import re

def test_scene_detect(filepath):
    # Using a dummy small file creation for testing if no file provided
    cmd = [
        "ffmpeg", "-i", filepath,
        "-vf", "select='gt(scene,0.3)',showinfo",
        "-f", "null", "-"
    ]
    
    print("Running:", " ".join(cmd))
    
    result = subprocess.run(
        cmd,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8"
    )
    
    output = result.stderr
    
    # Parse scene times
    # Example format: [Parsed_showinfo_1 @ 000001c34a310c80] n:   0 pts:   2184 pts_time:0.024195 ...
    scene_times = []
    for line in output.split('\n'):
        if 'Parsed_showinfo_' in line and 'pts_time:' in line:
            # Extract pts_time
            match = re.search(r'pts_time:([\d\.]+)', line)
            if match:
                scene_times.append(float(match.group(1)))
                
    print(f"Detected scene times: {scene_times}")

if __name__ == "__main__":
    # Let's create a 5 second dummy video with 2 scenes using ffmpeg
    subprocess.run([
        "ffmpeg", "-y", "-f", "lavfi", "-i", "testsrc=duration=2:size=320x240:rate=30",
        "scene1.mp4"
    ])
    subprocess.run([
        "ffmpeg", "-y", "-f", "lavfi", "-i", "smptebars=duration=3:size=320x240:rate=30",
        "scene2.mp4"
    ])
    with open("concat.txt", "w") as f:
        f.write("file 'scene1.mp4'\n")
        f.write("file 'scene2.mp4'\n")
    
    subprocess.run([
        "ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", "concat.txt", "-c", "copy", "test_video.mp4"
    ])
    
    test_scene_detect("test_video.mp4")
