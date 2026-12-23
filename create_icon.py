from PIL import Image, ImageDraw

size = 256

image = Image.new("RGBA", (size, size), (30, 64, 110, 255))
draw = ImageDraw.Draw(image)

# Git-style branching symbol
draw.line((75, 65, 75, 190), fill="white", width=14)
draw.line((75, 110, 175, 65), fill="white", width=14)

draw.ellipse((52, 42, 98, 88), fill="white")
draw.ellipse((152, 42, 198, 88), fill="white")
draw.ellipse((52, 167, 98, 213), fill="white")

image.save(
    "assets/autogithubsync.ico",
    format="ICO",
    sizes=[(16, 16), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)]
)

print("Application icon created successfully.")