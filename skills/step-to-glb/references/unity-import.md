# Unity import notes (glTFast)

Learned importing a ~1,000-part machine assembly (glb from this skill) into Unity 6 / URP with
glTFast 6.x. Read this only when the glb is going into Unity.

## Import

- Package: glTFast (`com.unity.cloud.gltfast`). Copy the glb into its own folder under `Assets/`;
  it imports when Unity regains focus (or after `AssetDatabase.Refresh()`). Check the Console.
- glTF is metres, so keep scale 1 (CAD OBJ exports are often millimetres and need 0.001 - a glb
  does not).
- Git without LFS rejects files over 100 MB (GitHub). Check the size before committing; lower the
  density rather than splitting the model.
- Only copy into the project when the user asked for it. Never overwrite a glb that a scene already
  uses (see "New CAD revision").

## Orientation

- glTFast keeps glTF's Y-up. If `step2glb.py inspect --locate` shows the model's up is **-Z**
  (typical for a Y-up CAD model converted with FreeCAD), rotate the instance `Euler(90, 0, 0)`.
  It is +90: -90 puts the model upside down. If up is **+Z**, use `Euler(-90, 0, 0)` (derived
  from the -Z case, not yet seen in Unity: confirm with the landmarks below).
  Or stand the glb up once with `step2glb.py orient` and use no rotation.
- Verify with two named landmarks (a bottom part's world y must be below a top part's), not with
  the bounding box: two extents of a machine are often within a few percent of each other.
- Ground it: shift the instance so the combined renderer bounds have `min.y = 0`.

## Materials

- A glb without colours gets glTFast's default material. Create one shared URP/Lit material
  (light grey) and assign it to every renderer; one shared material keeps SRP batching effective.
- Every CAD face is its own sub-mesh, so one part can have 100+ material slots.
  `renderer.sharedMaterial = m` changes slot 0 only; assign the whole array:

  ```csharp
  r.sharedMaterials = System.Linq.Enumerable.Repeat(m, r.sharedMaterials.Length).ToArray();
  ```

- The per-face sub-meshes also allow colouring single faces (a screen inside a bezel, engraved
  text): pick sub-meshes by size or facing direction.
- When checking colours, read the material's `_BaseColor` before concluding a colour is wrong:
  a white material at a grazing angle reflects the sky and looks blue-grey.

## Editor quirks seen with ~15k renderers

- The whole model looks translucent blue: that is the selection highlight of the selected prefab
  instance. Click empty space in the Hierarchy.
- Unity 6 crashed in `D3D12Fence::Wait` (GPU timeout) on DX12 with ~15k renderers; putting DX11
  first in Player Settings > Graphics APIs fixed it.

## New CAD revision

- Import the new glb as a separate asset next to the old one. If the scene's instance of the old
  model carries many overrides (moved parts, added components, pivots, re-parenting), replacing the
  asset underneath it breaks or silently drops them; migrate deliberately.
- Run `step2glb.py compare old.glb new.glb` first to see which parts were added or renamed.
