"""
ui -- the windows (tkinter + matplotlib), and the plumbing only they need.

``tkbase``         forms, progress / worker thread, the image panel, colormaps
``data``           the dataset objects the viewers work on (no GUI)
``viewers``        cut, map contour + its cuts, spatial (SPEM) scan, frozen
                   slices
``analysis``       k conversion (map and cut), arbitrary cut, FS correction,
                   Fermi edge fit
``curves``         the curve viewer (EDC / MDC taken off a viewer)
``kzmap``          align the Fermi levels of a kz map
``kzconv``         kz map -> momentum (k_z, k_par)
``loader_dialog``  the Load-data window; ``filebrowser`` its file list
``memory``         the memory bar and panel
``list_actions``   which right-click entries fit a selection (no GUI)

This is the only package that imports tkinter / the matplotlib Tk backend.
"""
