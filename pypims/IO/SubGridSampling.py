# SGS Preprocessor for Sub-Grid Sampling from High-Resolution DEM
# 利用高分辨率 DEM 生成亚网格水力表的预处理器

import numpy as np
import os
import warnings
from .Raster import Raster

class SGSPreprocessor:
    def __init__(self, dem_path, ratio, num_levels = 1000):
        """
        Initialize SGS Preprocessor
        初始化亚网格预处理器。
        :param dem_path: Path to high-resolution DEM file (.asc)
            高分辨率 DEM 文件路径。
        :param ratio: Sampling ratio (Coarse grid cell size / DEM cell size), must be an integer
            粗格尺寸与细 DEM 尺寸之比，必须为整数。
        :param num_levels: Number of uniform water levels for lookup tables (default: 1000).
            查表使用的均匀水位层数，默认为 1000。
        """
        self.ratio = int(ratio)
        self.dem_path = dem_path
        self.num_levels = int(num_levels)
        if self.ratio < 1:
            raise ValueError("Ratio must be >= 1")

        # Read DEM
        # 读取 DEM
        self.dem = Raster(dem_path)
        self.fine_data = self.dem.array
        self.nodata = self.dem.header['NODATA_value']
        self.fine_cellsize = self.dem.header['cellsize']
        
        # Calculate coarse grid dimensions
        # 计算粗格尺寸
        self.fine_rows, self.fine_cols = self.fine_data.shape
        self.coarse_rows = self.fine_rows // self.ratio
        self.coarse_cols = self.fine_cols // self.ratio
        self.coarse_cellsize = self.fine_cellsize * self.ratio

        # Crop DEM to fit coarse grid perfectly
        # 裁切 DEM，使细像元可整倍数组成粗格
        self.fine_data = self.fine_data[:self.coarse_rows*self.ratio, :self.coarse_cols*self.ratio]
        
        # Handle NODATA (set to NaN to avoid affecting calculations)
        # 将 NoData 转为 NaN，避免参与数值积分
        self.fine_data = self.fine_data.astype(np.float32)
        self.fine_data[self.fine_data == self.nodata] = np.nan

        print(f"--- SGS Preprocessing ---")
        print(f"Ratio: {self.ratio}")
        print(f"Fine Grid: {self.fine_rows}x{self.fine_cols} ({self.fine_cellsize}m)")
        print(f"Coarse Grid: {self.coarse_rows}x{self.coarse_cols} ({self.coarse_cellsize}m)")

    def compute_cell_volume_tables(self):
        """
        Compute Volume-Elevation (V-z) curve for each coarse grid cell
        Number of levels is determined by self.num_levels
        为每个粗格计算体积—水位曲线，采样层数由 self.num_levels 指定。
        :return: (z_table, vol_table, min_z_table, max_z_table, max_vol_table)
        """
        # Reshape array to extract blocks for each coarse grid
        # 重排数组以提取每个粗格中的细像元块
        # Shape: (coarse_rows, ratio, coarse_cols, ratio) -> (coarse_rows, coarse_cols, ratio, ratio)
        # 数组维度按粗行、粗列、格内细行、格内细列排列
        blocks = self.fine_data.reshape(self.coarse_rows, self.ratio, self.coarse_cols, self.ratio).transpose(0, 2, 1, 3)
        blocks_flat = blocks.reshape(self.coarse_rows, self.coarse_cols, -1)

        num_levels = self.num_levels
        fine_area = self.fine_cellsize ** 2

        # Build validity mask: valid if at least one fine pixel is not NaN
        # 至少一个细像元有效时，该粗格有效
        valid_mask = ~np.all(np.isnan(blocks_flat), axis=2)

        # Build packed cell id map to match CartesianFvMesh ordering:
        # 压缩格号映射与 CartesianFvMesh 的编号一致：
        # ids increase from South->North (bottom->top), and West->East within each row.
        # 由南向北逐行编号，每行由西向东递增。
        cell_id_map = -np.ones((self.coarse_rows, self.coarse_cols), dtype=np.int32)
        cnt = 0
        for r_from_bottom in range(self.coarse_rows):
            r = self.coarse_rows - 1 - r_from_bottom
            for c in range(self.coarse_cols):
                if valid_mask[r, c]:
                    cell_id_map[r, c] = cnt
                    cnt += 1

        num_cells = int(cnt)

        # Initialize packed tables
        # 初始化按有效格号排列的表
        z_table = np.zeros((num_cells, num_levels), dtype=np.float32)
        vol_table = np.zeros((num_cells, num_levels), dtype=np.float32)
        min_z_table = np.zeros((num_cells,), dtype=np.float32)
        max_z_table = np.zeros((num_cells,), dtype=np.float32)
        max_vol_table = np.zeros((num_cells,), dtype=np.float32)

        print("Computing Cell Volume Curves...")

        for r in range(self.coarse_rows):
            for c in range(self.coarse_cols):
                cell_id = cell_id_map[r, c]
                if cell_id < 0:
                    continue

                pixels = blocks_flat[r, c, :]
                pixels = pixels[~np.isnan(pixels)]
                if len(pixels) == 0:
                    continue

                z_min = np.min(pixels)
                z_max = np.max(pixels)

                min_z_table[cell_id] = z_min
                max_z_table[cell_id] = z_max

                # Uniform water levels for texture interpolation
                # 以均匀水位采样供纹理插值使用
                levels = np.linspace(z_min, z_max, num_levels, dtype=np.float32)
                z_table[cell_id, :] = levels

                depths = np.maximum(0, levels[:, np.newaxis] - pixels[np.newaxis, :])
                vol_table[cell_id, :] = np.sum(depths, axis=1) * fine_area
                max_vol_table[cell_id] = vol_table[cell_id, -1]

        # Store maps for later face-table generation (packed indexing)
        # 保存编号映射，供后续生成面表使用
        self._sgs_valid_mask = valid_mask
        self._sgs_cell_id_map = cell_id_map
        self._sgs_num_cells = num_cells

        return z_table, vol_table, min_z_table, max_z_table, max_vol_table

    def compute_face_area_tables(self):
        r"""
                Compute face hydraulic geometry curves for coarse grid boundaries.

                Outputs per face, per packed coarse cell:
                    - A(eta): wetted cross-section area (m^2)
                    - Lw(eta): wetted width along the face (m)

                We sample fine-grid elevations along each coarse-face gridline.
                For internal faces, we build a conservative “control elevation” on the interface by
                taking the per-sample maximum from the two sides of the interface (left/right or up/down).
                This ensures that the same internal face curve is used by the two adjacent cells.

                    z_ctrl,i = max(z_left,i, z_right,i)
                    A(eta) = \sum_i max(0, eta - z_ctrl,i) * ds
                    Lw(eta) = (count of i where eta > z_ctrl,i) * ds

                where ds = fine_cellsize.

        Includes Vertical Faces (East/West) and Horizontal Faces (North/South)
        Number of levels is determined by self.num_levels
        计算每格东、西、北、南面的过水面积 A(eta) 与湿宽 Lw(eta)。
        沿粗格边界采样细地形；内面逐样本取两侧高程较大值作为控制高程，
        保证相邻两格共享相同的面曲线。面积单位为 m²，湿宽为 m，ds 为细格尺寸。
        水位采样层数由 self.num_levels 指定。
        """
        print("Computing Face Area Curves...")

        # Ensure cell id map exists (compute_cell_volume_tables stores it)
        # 确保体积表生成阶段已创建格号映射
        if not hasattr(self, '_sgs_cell_id_map'):
            self.compute_cell_volume_tables()

        cell_id_map = self._sgs_cell_id_map
        num_cells = int(self._sgs_num_cells)

        num_levels = self.num_levels

        # Store face curves per packed cell id.
        # 面曲线按有效格号保存。
        # We provide four per-cell faces: East/West/North/South.
        # 每格分别提供东、西、北、南四面。
        # To improve conservation, each face curve is computed from a shared “gridline” key
        # 每个面曲线使用共享格线键计算，
        # so that internal faces are identical for the two adjacent cells.
        # 使相邻两格读取相同的内面几何。
        face_e_area = np.zeros((num_cells, num_levels), dtype=np.float32)
        face_e_width = np.zeros((num_cells, num_levels), dtype=np.float32)
        face_e_min_z = np.zeros((num_cells,), dtype=np.float32)
        face_e_max_z = np.zeros((num_cells,), dtype=np.float32)
        face_e_max_area = np.zeros((num_cells,), dtype=np.float32)
        face_e_max_width = np.zeros((num_cells,), dtype=np.float32)

        face_w_area = np.zeros((num_cells, num_levels), dtype=np.float32)
        face_w_width = np.zeros((num_cells, num_levels), dtype=np.float32)
        face_w_min_z = np.zeros((num_cells,), dtype=np.float32)
        face_w_max_z = np.zeros((num_cells,), dtype=np.float32)
        face_w_max_area = np.zeros((num_cells,), dtype=np.float32)
        face_w_max_width = np.zeros((num_cells,), dtype=np.float32)

        face_n_area = np.zeros((num_cells, num_levels), dtype=np.float32)
        face_n_width = np.zeros((num_cells, num_levels), dtype=np.float32)
        face_n_min_z = np.zeros((num_cells,), dtype=np.float32)
        face_n_max_z = np.zeros((num_cells,), dtype=np.float32)
        face_n_max_area = np.zeros((num_cells,), dtype=np.float32)
        face_n_max_width = np.zeros((num_cells,), dtype=np.float32)

        face_s_area = np.zeros((num_cells, num_levels), dtype=np.float32)
        face_s_width = np.zeros((num_cells, num_levels), dtype=np.float32)
        face_s_min_z = np.zeros((num_cells,), dtype=np.float32)
        face_s_max_z = np.zeros((num_cells,), dtype=np.float32)
        face_s_max_area = np.zeros((num_cells,), dtype=np.float32)
        face_s_max_width = np.zeros((num_cells,), dtype=np.float32)

        # Caches for shared gridline faces
        # 缓存共享格线上的面曲线
        # Vertical gridlines keyed by (r, gv) where gv in [0..coarse_cols]
        # 竖直格线使用 (r, gv) 键，gv 范围为 [0..coarse_cols]
        # Horizontal gridlines keyed by (gh, c) where gh in [0..coarse_rows]
        # 水平格线使用 (gh, c) 键，gh 范围为 [0..coarse_rows]
        v_cache = {}
        h_cache = {}

        def _vertical_face_curve(r, gv):
            key = (r, gv)
            cached = v_cache.get(key)
            if cached is not None:
                return cached

            # Gridline at fine_col_right = gv*ratio is the boundary between columns fine_col_right-1 (left)
            # fine_col_right = gv*ratio 位于左侧列 fine_col_right-1
            # and fine_col_right (right). For internal faces we take per-sample max of both sides.
            # 与右侧列 fine_col_right 之间；内面逐样本取两侧高程的较大值。
            fine_col_right = int(gv * self.ratio)
            fine_col_left = int(fine_col_right - 1)

            row0 = int(r * self.ratio)
            row1 = int(min(row0 + self.ratio, self.fine_data.shape[0]))

            cols = int(self.fine_data.shape[1])
            samples = []
            if 0 <= fine_col_left < cols:
                samples.append(self.fine_data[row0:row1, fine_col_left])
            if 0 <= fine_col_right < cols:
                samples.append(self.fine_data[row0:row1, fine_col_right])

            if len(samples) == 0:
                pixels_ctrl = np.array([], dtype=np.float32)
            elif len(samples) == 1:
                pixels_ctrl = samples[0]
            else:
                # np.fmax ignores NaNs (treats NaN as missing) unlike np.maximum
                # np.fmax 将 NaN 视为缺失，与 np.maximum 的行为不同
                pixels_ctrl = np.fmax(samples[0], samples[1])

            pixels_ctrl = pixels_ctrl.astype(np.float32, copy=False)
            pixels_ctrl = pixels_ctrl[~np.isnan(pixels_ctrl)]

            if len(pixels_ctrl) == 0:
                curve = (
                    np.zeros((num_levels,), dtype=np.float32),  # area
                    # 过水面积
                    np.zeros((num_levels,), dtype=np.float32),  # width
                    # 湿宽
                    0.0,  # z_min
                    # 最小控制高程
                    0.0,  # z_max
                    # 最大控制高程
                    0.0,  # max_area
                    # 表顶过水面积
                    0.0,  # max_width
                    # 最大有效湿宽
                )
            else:
                z_min = float(np.min(pixels_ctrl))
                z_max = float(np.max(pixels_ctrl))
                levels = np.linspace(z_min, z_max, num_levels, dtype=np.float32)
                depths = np.maximum(0, levels[:, np.newaxis] - pixels_ctrl[np.newaxis, :])
                area = np.sum(depths, axis=1).astype(np.float32) * self.fine_cellsize
                width = (np.sum(depths > 0, axis=1).astype(np.float32) * self.fine_cellsize)
                max_width = float(len(pixels_ctrl) * self.fine_cellsize)
                curve = (area, width, z_min, z_max, float(area[-1]), max_width)

            v_cache[key] = curve
            return curve

        def _horizontal_face_curve(gh, c):
            key = (gh, c)
            cached = h_cache.get(key)
            if cached is not None:
                return cached

            # Gridline at fine_row_down = gh*ratio is the boundary between rows fine_row_down-1 (up)
            # fine_row_down = gh*ratio 位于上侧行 fine_row_down-1
            # and fine_row_down (down). For internal faces we take per-sample max of both sides.
            # 与下侧行 fine_row_down 之间；内面逐样本取两侧高程的较大值。
            fine_row_down = int(gh * self.ratio)
            fine_row_up = int(fine_row_down - 1)

            col0 = int(c * self.ratio)
            col1 = int(min(col0 + self.ratio, self.fine_data.shape[1]))

            rows = int(self.fine_data.shape[0])
            samples = []
            if 0 <= fine_row_up < rows:
                samples.append(self.fine_data[fine_row_up, col0:col1])
            if 0 <= fine_row_down < rows:
                samples.append(self.fine_data[fine_row_down, col0:col1])

            if len(samples) == 0:
                pixels_ctrl = np.array([], dtype=np.float32)
            elif len(samples) == 1:
                pixels_ctrl = samples[0]
            else:
                pixels_ctrl = np.fmax(samples[0], samples[1])

            pixels_ctrl = pixels_ctrl.astype(np.float32, copy=False)
            pixels_ctrl = pixels_ctrl[~np.isnan(pixels_ctrl)]

            if len(pixels_ctrl) == 0:
                curve = (
                    np.zeros((num_levels,), dtype=np.float32),  # area
                    # 过水面积
                    np.zeros((num_levels,), dtype=np.float32),  # width
                    # 湿宽
                    0.0,  # z_min
                    # 最小控制高程
                    0.0,  # z_max
                    # 最大控制高程
                    0.0,  # max_area
                    # 表顶过水面积
                    0.0,  # max_width
                    # 最大有效湿宽
                )
            else:
                z_min = float(np.min(pixels_ctrl))
                z_max = float(np.max(pixels_ctrl))
                levels = np.linspace(z_min, z_max, num_levels, dtype=np.float32)
                depths = np.maximum(0, levels[:, np.newaxis] - pixels_ctrl[np.newaxis, :])
                area = np.sum(depths, axis=1).astype(np.float32) * self.fine_cellsize
                width = (np.sum(depths > 0, axis=1).astype(np.float32) * self.fine_cellsize)
                max_width = float(len(pixels_ctrl) * self.fine_cellsize)
                curve = (area, width, z_min, z_max, float(area[-1]), max_width)

            h_cache[key] = curve
            return curve

        for r in range(self.coarse_rows):
            for c in range(self.coarse_cols):
                cell_id = cell_id_map[r, c]
                if cell_id < 0:
                    continue

                # East/West use vertical gridlines gv=c+1 and gv=c
                # 东、西面对应竖直格线 gv=c+1 和 gv=c
                area, width, zmin, zmax, amax, wmax = _vertical_face_curve(r, c + 1)
                face_e_area[cell_id, :] = area
                face_e_width[cell_id, :] = width
                face_e_min_z[cell_id] = zmin
                face_e_max_z[cell_id] = zmax
                face_e_max_area[cell_id] = amax
                face_e_max_width[cell_id] = wmax

                area, width, zmin, zmax, amax, wmax = _vertical_face_curve(r, c)
                face_w_area[cell_id, :] = area
                face_w_width[cell_id, :] = width
                face_w_min_z[cell_id] = zmin
                face_w_max_z[cell_id] = zmax
                face_w_max_area[cell_id] = amax
                face_w_max_width[cell_id] = wmax

                # North/South use horizontal gridlines gh=r and gh=r+1
                # 北、南面对应水平格线 gh=r 和 gh=r+1
                area, width, zmin, zmax, amax, wmax = _horizontal_face_curve(r, c)
                face_n_area[cell_id, :] = area
                face_n_width[cell_id, :] = width
                face_n_min_z[cell_id] = zmin
                face_n_max_z[cell_id] = zmax
                face_n_max_area[cell_id] = amax
                face_n_max_width[cell_id] = wmax

                area, width, zmin, zmax, amax, wmax = _horizontal_face_curve(r + 1, c)
                face_s_area[cell_id, :] = area
                face_s_width[cell_id, :] = width
                face_s_min_z[cell_id] = zmin
                face_s_max_z[cell_id] = zmax
                face_s_max_area[cell_id] = amax
                face_s_max_width[cell_id] = wmax

        return (
            (face_e_area, face_e_width, face_e_min_z, face_e_max_z, face_e_max_area, face_e_max_width),
            (face_w_area, face_w_width, face_w_min_z, face_w_max_z, face_w_max_area, face_w_max_width),
            (face_n_area, face_n_width, face_n_min_z, face_n_max_z, face_n_max_area, face_n_max_width),
            (face_s_area, face_s_width, face_s_min_z, face_s_max_z, face_s_max_area, face_s_max_width),
        )

    def compute_inverse_volume_tables(self, z_table, vol_table):
        """
        Compute Inverse Volume Lookup Table (Z from Volume)
        For V > V_max, extrapolate with valid fine-pixel area: z = z_max + (V - V_max) / ValidArea.
        生成体积到水位的反查表；表顶外使用有效细像元面积线性延拓。
        """
        num_cells, num_levels = z_table.shape
        z_from_v_table = np.zeros_like(z_table)
        max_vol_table = np.zeros((num_cells,), dtype=np.float32)  # V_max per cell
        # 每格表顶体积 V_max
        max_z_table = np.zeros((num_cells,), dtype=np.float32)    # Z_max per cell
        # 每格表顶高程 Z_max
        
        # No buffer height needed, we use linear extrapolation beyond max terrain
        # 不需要缓冲高度，超过最高地形后使用线性延拓
        
        print("Computing Inverse Volume Tables (Optimized for precision)...")
        
        for cell_id in range(num_cells):
            zs = z_table[cell_id, :]
            vs = vol_table[cell_id, :]

            # The z_table ends exactly at max pixel elevation
            # 水位表终点为最高像元高程
            v_max = float(vs[-1])
            z_max = float(zs[-1])

            max_vol_table[cell_id] = v_max
            max_z_table[cell_id] = z_max

            if v_max <= 1e-6:
                z_from_v_table[cell_id, :] = zs[0]
                continue

            # Create uniform volume steps up to V_max
            # 从零到 V_max 建立均匀体积采样
            target_vs = np.linspace(0, v_max, num_levels)

            # Interpolate Z for these volumes
            # 插值求取各体积对应水位
            z_interp = np.interp(target_vs, vs, zs)
            z_from_v_table[cell_id, :] = z_interp
                
        return z_from_v_table, max_vol_table, max_z_table

    def compute_cell_wetted_area_perimeter_tables(self, z_table=None):
        """Compute wetted planform area Aw(eta) and wetted perimeter Pw(eta) for each packed coarse cell.

        Definitions:
          - Aw(eta): sum of areas of fine pixels with bed elevation z <= eta (within the coarse cell).
          - Pw(eta): total length of bed boundary in contact with water. Approximated on raster grid as
            the number of wet-dry edges (including edges adjacent to NaN/invalid pixels and cell outer boundary)
            times the fine cell size.

        Notes:
          - Uses the same per-cell uniform eta levels as z_table if provided; otherwise uses linspace(min_z,max_z).
          - Treats NaN pixels as invalid/dry.
        计算单元平面湿面积 Aw 和平面湿区周长 Pw。Aw 对 z <= eta 的有效像元计面积；
        Pw 统计内部干湿边及无效像元、粗格外侧相邻湿边的长度。
        使用与水位表一致的采样层，NaN 按无效/干区处理。
        Pw 不是河道横断面湿周，当前 v9 摩阻不使用它。
        """

        print("Computing Cell Wetted Area/Perimeter Curves...")

        if not hasattr(self, '_sgs_cell_id_map'):
            # This also prepares packed indexing
            # 同时建立有效格压缩编号
            z_table_vol, _, _, _, _ = self.compute_cell_volume_tables()
            if z_table is None:
                z_table = z_table_vol

        cell_id_map = self._sgs_cell_id_map
        num_cells = int(self._sgs_num_cells)
        num_levels = int(self.num_levels)

        fine_area = float(self.fine_cellsize ** 2)
        fine_edge = float(self.fine_cellsize)

        # Extract coarse blocks (r, c, i, j)
        # 提取粗格块 (r, c, i, j)
        blocks = self.fine_data.reshape(self.coarse_rows, self.ratio, self.coarse_cols, self.ratio).transpose(0, 2, 1, 3)

        aw_table = np.zeros((num_cells, num_levels), dtype=np.float32)
        pw_table = np.zeros((num_cells, num_levels), dtype=np.float32)
        max_aw_table = np.zeros((num_cells,), dtype=np.float32)
        max_pw_table = np.zeros((num_cells,), dtype=np.float32)

        for r in range(self.coarse_rows):
            for c in range(self.coarse_cols):
                cell_id = cell_id_map[r, c]
                if cell_id < 0:
                    continue

                Z = blocks[r, c, :, :].astype(np.float32, copy=False)
                V = ~np.isnan(Z)
                if not np.any(V):
                    continue

                z_valid = Z[V].ravel()

                if z_table is not None:
                    levels = z_table[cell_id, :].astype(np.float32, copy=False)
                else:
                    z_min = float(np.min(z_valid))
                    z_max = float(np.max(z_valid))
                    levels = np.linspace(z_min, z_max, num_levels, dtype=np.float32)

                # --- Aw(eta): count of pixels with z <= eta ---
                # Aw(eta)：统计 z <= eta 的有效像元面积
                z_sorted = np.sort(z_valid)
                wet_counts = np.searchsorted(z_sorted, levels, side='right').astype(np.int32)
                aw = wet_counts.astype(np.float32) * np.float32(fine_area)
                aw_table[cell_id, :] = aw
                max_aw_table[cell_id] = aw[-1]

                # --- Pw(eta): count wet-dry edges (internal) + wet edges against invalid/outside ---
                # Pw(eta)：内部干湿边长度加与无效/域外像元相邻的湿边长度
                # Internal edges where both pixels are valid: edge is active when min(z1,z2) <= eta < max(z1,z2)
                # 两侧像元均有效的内边，在 min(z1,z2) <= eta < max(z1,z2) 时为干湿边
                internal_min = []
                internal_max = []

                # Horizontal internal edges
                # 水平内边
                ZL = Z[:, :-1]
                ZR = Z[:, 1:]
                VL = V[:, :-1]
                VR = V[:, 1:]
                both = VL & VR
                if np.any(both):
                    zmin = np.minimum(ZL, ZR)[both].ravel()
                    zmax = np.maximum(ZL, ZR)[both].ravel()
                    internal_min.append(zmin)
                    internal_max.append(zmax)

                # Vertical internal edges
                # 竖直内边
                ZU = Z[:-1, :]
                ZD = Z[1:, :]
                VU = V[:-1, :]
                VD = V[1:, :]
                both = VU & VD
                if np.any(both):
                    zmin = np.minimum(ZU, ZD)[both].ravel()
                    zmax = np.maximum(ZU, ZD)[both].ravel()
                    internal_min.append(zmin)
                    internal_max.append(zmax)

                if len(internal_min) > 0:
                    internal_min = np.sort(np.concatenate(internal_min).astype(np.float32, copy=False))
                    internal_max = np.sort(np.concatenate(internal_max).astype(np.float32, copy=False))
                    # count(min <= eta) - count(max <= eta)
                    # 利用两组累计计数之差统计活动干湿边
                    cmin = np.searchsorted(internal_min, levels, side='right').astype(np.int32)
                    cmax = np.searchsorted(internal_max, levels, side='right').astype(np.int32)
                    internal_active = (cmin - cmax)
                else:
                    internal_active = np.zeros((num_levels,), dtype=np.int32)

                # Boundary edges: valid pixel adjacent to invalid pixel OR outside the coarse-cell block.
                # 边界边：有效像元与无效像元或粗格外侧相邻的边。
                boundary_thresholds = []

                # Outer boundary of the coarse cell block (outside treated as dry)
                # 粗格块外边界，外侧按干区处理
                boundary_thresholds.append(Z[:, 0][V[:, 0]].ravel())
                boundary_thresholds.append(Z[:, -1][V[:, -1]].ravel())
                boundary_thresholds.append(Z[0, :][V[0, :]].ravel())
                boundary_thresholds.append(Z[-1, :][V[-1, :]].ravel())

                # Interfaces between valid and invalid pixels inside the block
                # 格内有效与无效像元之间的界面
                # Horizontal
                # 水平方向
                left_valid = VL
                right_valid = VR
                if np.any(left_valid & ~right_valid):
                    boundary_thresholds.append(ZL[left_valid & ~right_valid].ravel())
                if np.any(~left_valid & right_valid):
                    boundary_thresholds.append(ZR[~left_valid & right_valid].ravel())

                # Vertical
                # 竖直方向
                up_valid = VU
                down_valid = VD
                if np.any(up_valid & ~down_valid):
                    boundary_thresholds.append(ZU[up_valid & ~down_valid].ravel())
                if np.any(~up_valid & down_valid):
                    boundary_thresholds.append(ZD[~up_valid & down_valid].ravel())

                boundary_thresholds = [arr for arr in boundary_thresholds if arr.size > 0]
                if len(boundary_thresholds) > 0:
                    boundary_thresholds = np.sort(np.concatenate(boundary_thresholds).astype(np.float32, copy=False))
                    boundary_active = np.searchsorted(boundary_thresholds, levels, side='right').astype(np.int32)
                else:
                    boundary_active = np.zeros((num_levels,), dtype=np.int32)

                pw = (internal_active + boundary_active).astype(np.float32) * np.float32(fine_edge)
                pw_table[cell_id, :] = pw
                max_pw_table[cell_id] = pw[-1]

        return aw_table, pw_table, max_aw_table, max_pw_table

    def save_to_file(self, output_folder):
        """Save results to raw binary files (.dat) for C++.
        保存为 C++ 读取的原始二进制 .dat 文件。
        """
        if not os.path.exists(output_folder):
            os.makedirs(output_folder)
            
        z_vol, vol, min_z, max_z, max_vol = self.compute_cell_volume_tables()
        
        # Compute inverse table
        # 生成体积到水位的反表
        # Note: max_vol and max_z are also returned here, but we use the ones from compute_cell_volume_tables
        # 此处也返回 max_vol 和 max_z，但采用体积表阶段保存的值
        z_from_v, _, _ = self.compute_inverse_volume_tables(z_vol, vol)

        (
            (area_e, width_e, e_min_z, e_max_z, e_max_area, e_max_width),
            (area_w, width_w, w_min_z, w_max_z, w_max_area, w_max_width),
            (area_n, width_n, n_min_z, n_max_z, n_max_area, n_max_width),
            (area_s, width_s, s_min_z, s_max_z, s_max_area, s_max_width),
        ) = self.compute_face_area_tables()

        # Cell wetted area and planar perimeter; v9 friction uses V/Aw, not Pw.
        # 单元湿面积与平面湿区周长表；当前摩阻使用 V/Aw，不使用 Pw
        aw, pw, max_aw, max_pw = self.compute_cell_wetted_area_perimeter_tables(z_table=z_vol)

        # Save as raw binary (.dat) for C++
        # 保存为 C++ 读取的原始二进制 .dat 文件
        z_vol.tofile(os.path.join(output_folder, "SGS_Cell_Z.dat"))
        vol.tofile(os.path.join(output_folder, "SGS_Cell_Vol.dat"))
        min_z.tofile(os.path.join(output_folder, "SGS_Cell_MinZ.dat"))
        max_z.tofile(os.path.join(output_folder, "SGS_Cell_MaxZ.dat"))
        max_vol.tofile(os.path.join(output_folder, "SGS_Cell_MaxVol.dat"))
        
        # Save inverse tables dat
        # 保存水位反表
        z_from_v.tofile(os.path.join(output_folder, "SGS_Cell_Z_from_Vol.dat"))

        # Face tables are stored per packed cell id (explicit 4-face outputs):
        # 面表按有效格号保存，显式输出四个方向：
        area_e.tofile(os.path.join(output_folder, "SGS_FaceE_Area.dat"))
        width_e.tofile(os.path.join(output_folder, "SGS_FaceE_Width.dat"))
        e_min_z.tofile(os.path.join(output_folder, "SGS_FaceE_MinZ.dat"))
        e_max_z.tofile(os.path.join(output_folder, "SGS_FaceE_MaxZ.dat"))
        e_max_area.tofile(os.path.join(output_folder, "SGS_FaceE_MaxArea.dat"))
        e_max_width.tofile(os.path.join(output_folder, "SGS_FaceE_MaxWidth.dat"))

        area_w.tofile(os.path.join(output_folder, "SGS_FaceW_Area.dat"))
        width_w.tofile(os.path.join(output_folder, "SGS_FaceW_Width.dat"))
        w_min_z.tofile(os.path.join(output_folder, "SGS_FaceW_MinZ.dat"))
        w_max_z.tofile(os.path.join(output_folder, "SGS_FaceW_MaxZ.dat"))
        w_max_area.tofile(os.path.join(output_folder, "SGS_FaceW_MaxArea.dat"))
        w_max_width.tofile(os.path.join(output_folder, "SGS_FaceW_MaxWidth.dat"))

        area_n.tofile(os.path.join(output_folder, "SGS_FaceN_Area.dat"))
        width_n.tofile(os.path.join(output_folder, "SGS_FaceN_Width.dat"))
        n_min_z.tofile(os.path.join(output_folder, "SGS_FaceN_MinZ.dat"))
        n_max_z.tofile(os.path.join(output_folder, "SGS_FaceN_MaxZ.dat"))
        n_max_area.tofile(os.path.join(output_folder, "SGS_FaceN_MaxArea.dat"))
        n_max_width.tofile(os.path.join(output_folder, "SGS_FaceN_MaxWidth.dat"))

        area_s.tofile(os.path.join(output_folder, "SGS_FaceS_Area.dat"))
        width_s.tofile(os.path.join(output_folder, "SGS_FaceS_Width.dat"))
        s_min_z.tofile(os.path.join(output_folder, "SGS_FaceS_MinZ.dat"))
        s_max_z.tofile(os.path.join(output_folder, "SGS_FaceS_MaxZ.dat"))
        s_max_area.tofile(os.path.join(output_folder, "SGS_FaceS_MaxArea.dat"))
        s_max_width.tofile(os.path.join(output_folder, "SGS_FaceS_MaxWidth.dat"))

        # Cell Aw/Pw tables (stored per packed cell id)
        # 单元 Aw/Pw 表按有效格号保存
        aw.tofile(os.path.join(output_folder, "SGS_Cell_Aw.dat"))
        pw.tofile(os.path.join(output_folder, "SGS_Cell_Pw.dat"))
        max_aw.tofile(os.path.join(output_folder, "SGS_Cell_MaxAw.dat"))
        max_pw.tofile(os.path.join(output_folder, "SGS_Cell_MaxPw.dat"))

        # output sgs_ratio.txt
        # 输出粗化倍数文件 sgs_ratio.txt
        with open(os.path.join(output_folder, "sgs_ratio.txt"), 'w') as f:
            f.write(f"{self.ratio}\n")
        
        print(f"Sub-Grid Sampling tables saved to {output_folder} (dat)")

    def get_coarse_dem(self, method = 'mean'):
        """
        Generate coarse DEM from fine DEM
        由细 DEM 生成粗格 DEM。
        :param method: 'mean' or 'min'
            粗格代表高程取平均值或最小值。
        :return: (array, header)
        """
        # Reshape to blocks: (rows, cols, ratio*ratio)
        # 重排为 (粗行, 粗列, 格内像元)
        blocks = self.fine_data.reshape(self.coarse_rows, self.ratio, self.coarse_cols, self.ratio).transpose(0, 2, 1, 3)
        blocks_flat = blocks.reshape(self.coarse_rows, self.coarse_cols, -1)
        
        coarse_array = np.zeros((self.coarse_rows, self.coarse_cols), dtype=np.float32)
        
        if method == 'mean':
            with warnings.catch_warnings():
                warnings.simplefilter("ignore", category=RuntimeWarning)
                coarse_array = np.nanmean(blocks_flat, axis=2)
        elif method == 'min':
            with warnings.catch_warnings():
                warnings.simplefilter("ignore", category=RuntimeWarning)
                coarse_array = np.nanmin(blocks_flat, axis=2)
        
        # Construct header
        # 生成栅格头
        header = self.dem.header.copy()
        header['nrows'] = self.coarse_rows
        header['ncols'] = self.coarse_cols
        header['cellsize'] = self.coarse_cellsize
        
        # Update yllcorner because the grid was cropped from the bottom
        # 底部裁切后更新左下角纵坐标 yllcorner
        # Top Y remains the same: old_yll + old_rows * old_cellsize = new_yll + new_rows * new_cellsize
        # 保持顶部纵坐标不变：原域顶部等于裁切后顶部
        # new_yll = old_yll + old_rows * old_cellsize - new_rows * new_cellsize
        # 新左下角纵坐标由旧顶部坐标减去新域高度得到
        # Note: new_rows * new_cellsize = coarse_rows * (fine_cellsize * ratio)
        # 新域高度等于粗行数乘以粗格尺寸
        old_height = self.fine_rows * self.fine_cellsize
        new_height = self.coarse_rows * self.coarse_cellsize
        header['yllcorner'] = header['yllcorner'] + (old_height - new_height)

        # Replace NaNs with NODATA
        # 将 NaN 还原为 NoData
        coarse_array[np.isnan(coarse_array)] = header['NODATA_value']
        
        # Save coarse DEM to file
        # 保存粗格 DEM
        if hasattr(self, 'dem_path') and self.dem_path:
            base_name = os.path.splitext(os.path.basename(self.dem_path))[0]
            cellsize_val = self.coarse_cellsize
            cellsize_str = f"{int(cellsize_val)}" if float(cellsize_val).is_integer() else f"{cellsize_val}"
            new_filename = f"{base_name}_{cellsize_str}m_Coarse.asc"
            output_path = os.path.join(os.path.dirname(self.dem_path), new_filename)
            
            print(f"Saving coarse DEM to {output_path}...")
            Raster(array=coarse_array, header=header).write(output_path)

        return coarse_array, header
