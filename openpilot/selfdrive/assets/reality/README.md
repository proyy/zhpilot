# Reality View meshes

The two geometry packs are derived from Mint models offered under [CC0 1.0](https://creativecommons.org/publicdomain/zero/1.0/).
The sedan represents ego. A dark SUV represents a fused lead. Camera detections use a grey sedan or a taller, lighter variant of the SUV. The renderer builds separate coach and box truck meshes directly in vehicle.cc when consecutive observations agree on the body type. The silhouettes are approximate. Only ego lamps reflect live pedal and indicator inputs.

| Pack | Source | Source GLB SHA-256 |
|---|---|---|
| sedan.npz | [Silver Sedan Car](https://mint.gg/free-3d-models/silver-sedan-car) | 2d8ddf500d0c52fba30eb434afc0cf8d1efec6136ce9acc344c4c94a64041e63 |
| suv.npz | [Black SUV](https://mint.gg/free-3d-models/black-suv) | e24fdf635985fabcd82afd75c2a5e21f001ca081b50ea0276272cdef4865b1dc |

Each file contains float32 positions, normals and UVs in an N×8 array, uint16 triangle indices and an 8-bit 768×768 reflectance map. The source coordinates and normals are rotated into the renderer's right, forward, up axes using (−X, Z, Y). The vehicle is scaled to 4.75 m and translated to ground level with the rear bumper at zero. The SUV height is scaled by 0.865. The texture uses the green channel of the first base color image after Lanczos resampling. Paint, glazing, lighting and contact shadows are evaluated locally in vehicle.cc.
