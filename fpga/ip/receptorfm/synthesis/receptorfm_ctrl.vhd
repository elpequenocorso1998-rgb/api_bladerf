-- receptorfm_ctrl.vhd
--
-- Esclavo Wishbone de control de los bloques DSP de receptorFM.
--
-- CÓMO SE LLEGA HASTA AQUÍ (ver docs/fpga/PROMPT_CONTINUAR_FPGA.md)
-- ----------------------------------------------------------------
--   Python (hal.py)
--     -> bladerf_wishbone_master_write(dev, offset, val)   [libbladeRF]
--     -> paquete 32x32, target NIOS_PKT_32x32_TARGET_WB_MSTR
--     -> Nios: IOWR_32DIRECT(WISHBONE_MASTER_0_BASE, offset, val)
--     -> bus wbm (el wishbone_master del sistema Nios, base 0x10000000)
--     -> este bloque
--
-- El sistema Nios expone los pines del wishbone_master con los nombres
-- `wbm_wb_*` y, en la revision `hosted`, quedan SIN CONDUCTOR: se les ha de
-- dar reloj (`wbm_wb_clk_i <= sys_clock`) y reset (`wbm_wb_rst_i <=
-- sys_reset`) desde bladerf-hosted.vhd. Con ambos dominios en sys_clock, el
-- FIFO de CDC interno del wishbone_master queda sin trabajo y el protocolo
-- del bus es el de un esclavo Wishbone simple de 1 ciclo:
--   * STB viene atado a 1 por el master.
--   * CYC alto cuando el master presenta {ADR, DAT, WE}.
--   * El esclavo latcha la transaccion en el flanco y devuelve ACK (y DAT_I
--     en las lecturas) un ciclo mas tarde. El master encadena transacciones
--     a 1 por ciclo, asi que el esclavo debe soportar back-to-back.
--   * SEL no se usa (el master lo gestiona solo internamente).
--
-- Mapa de registros (offset respecto a 0x10000000, palabras de 32 bits):
--
--   0x00  W  rx_decimation       [15:0]  1..64 (1 = bypass)
--   0x04  W  rx_shift            [7:0]   ceil(N*log2(R*M)) del diezmador
--   0x08  W  rx_dphase           [15:0]  firmado, NCO (8192 pasadas/vuelta)
--   0x0C  W  pm_window           [23:0]  muestras por ventana
--   0x10  W  pm_clip_threshold   [15:0]
--   0x14  W  tx_interpolation    [15:0]  1..64 (1 = bypass)
--   0x18  W  tx_shift            [7:0]
--   0x1C  W  tx_dphase           [15:0]  firmado
--   0x20  R  pm_power_lo         [31:0]  (clea el flag de status)
--   0x24  R  pm_power_hi         [23:0]  (id.)
--   0x28  R  pm_peak             [15:0]  (id.)
--   0x2C  R  pm_clips            [23:0]  (id.)
--   0x30  R  status              [0] resultado nuevo, [16:8] minor,
--                                          [24:16] mayor
--   0x34  R  version             0x000100
--   resto         0xDEADBEEF (sin mapear: asi se distingue de un 0 real)
--
-- CDC SALIDA (sys -> dominio de datos)
-- ------------------------------------
-- Cada registro escrito lleva un bit `req` que se conmuta en cada escritura.
-- En el dominio de datos se sincronizan por 2 FF el valor y el bit `req`
-- (cruzan alineados: se escribieron en el mismo ciclo sys). Al detectar el
-- flanco de `req` se cuenta 3 ciclos mas (el valor ya es estable en la
-- segunda etapa) y entonces se actualiza el puerto del bloque DSP.
--
-- Restriccion de uso: dos escrituras al MISMO registro separadas menos de
-- ~8 ciclos de sys pueden conmutar `req` dos veces antes de que el dominio
-- de datos vea el primer flanco y el cambio se perderia. El camino Nios
-- (UART -> paquete 32x32 -> IOWR) esta por encima de miles de ciclos, asi
-- que la practica nunca lo viola.
--
-- CDC ENTRADA (dominio RX -> sys)
-- --------------------------------
-- Al recibir `pm_result_valid`, el dominio RX lantea power/peak/clips en
-- sombras y conmuta un bit `result_req`. El dominio sys detecta el flanco
-- (2 FF), espera 3 ciclos para que las sombras (96 bits) se asienten,
-- publica los registros de lectura y arma el bit 0 de status. Un host
-- tipico sondea status y lee los valores (la lectura de cualquiera de
-- ellos limpia el flag).

library ieee;
    use ieee.std_logic_1164.all;
    use ieee.numeric_std.all;

entity receptorfm_ctrl is
    port (
        --! Bus Wishbone (el reloj del bus lo pone el conductor; en
        --! bladerf-hosted.vhd se le dara sys_clock).
        wb_clk       : in  std_logic;
        wb_rst       : in  std_logic;  --! Activo alto.
        wb_adr       : in  std_logic_vector(31 downto 0);
        wb_dat_o     : in  std_logic_vector(31 downto 0);
        wb_dat_i     : out std_logic_vector(31 downto 0);
        wb_we        : in  std_logic;
        wb_sel       : in  std_logic;  --! (no se usa)
        wb_stb       : in  std_logic;
        wb_ack       : out std_logic;
        wb_cyc       : in  std_logic;

        --! Dominio RX: salidas de control (ya sincronizadas) y resultados
        --! del power meter (cruzan a sys en este bloque).
        rx_clk       : in  std_logic;
        rx_rst       : in  std_logic;  --! Activo alto.
        rx_decimation      : out unsigned(15 downto 0);
        rx_shift           : out unsigned(7 downto 0);
        rx_dphase          : out signed(15 downto 0);
        pm_window_len      : out unsigned(23 downto 0);
        pm_clip_threshold  : out unsigned(15 downto 0);
        pm_power_sum       : in  unsigned(55 downto 0);
        pm_peak_mag        : in  unsigned(15 downto 0);
        pm_clip_count      : in  unsigned(23 downto 0);
        pm_result_valid    : in  std_logic;

        --! Dominio TX: salidas de control (ya sincronizadas).
        tx_clk       : in  std_logic;
        tx_rst       : in  std_logic;  --! Activo alto.
        tx_interpolation     : out unsigned(15 downto 0);
        tx_shift             : out unsigned(7 downto 0);
        tx_dphase            : out signed(15 downto 0)
    );
end entity;

architecture arch of receptorfm_ctrl is

    -- =================================================================
    -- Fichero de registros, dominio sys.
    -- =================================================================

    -- Registros de control (valor + bit de peticion que se conmuta).
    signal rx_dec_reg  : unsigned(15 downto 0) := (others => '0');
    signal rx_dec_req  : std_logic := '0';
    signal rx_shift_reg : unsigned(7 downto 0) := (others => '0');
    signal rx_shift_req : std_logic := '0';
    signal rx_dph_reg  : unsigned(15 downto 0) := (others => '0');
    signal rx_dph_req  : std_logic := '0';
    signal pm_win_reg  : unsigned(23 downto 0) := (others => '0');
    signal pm_win_req  : std_logic := '0';
    signal pm_thr_reg  : unsigned(15 downto 0) := (others => '0');
    signal pm_thr_req  : std_logic := '0';
    signal tx_int_reg  : unsigned(15 downto 0) := (others => '0');
    signal tx_int_req  : std_logic := '0';
    signal tx_shift_reg : unsigned(7 downto 0) := (others => '0');
    signal tx_shift_req : std_logic := '0';
    signal tx_dph_reg  : unsigned(15 downto 0) := (others => '0');
    signal tx_dph_req  : std_logic := '0';

    -- Registros de lectura (publicados por la via CDC de resultados).
    signal pm_power_hi : unsigned(23 downto 0) := (others => '0');
    signal pm_power_lo : unsigned(31 downto 0) := (others => '0');
    signal pm_peak_out : unsigned(15 downto 0) := (others => '0');
    signal pm_clips_out : unsigned(23 downto 0) := (others => '0');
    signal result_new  : std_logic := '0';

    -- =================================================================
    -- Esclavo Wishbone de 1 ciclo (soporta transacciones encadenadas).
    -- =================================================================

    signal pend_valid : std_logic := '0';
    signal pend_we    : std_logic := '0';
    signal pend_adr   : std_logic_vector(31 downto 0) := (others => '0');
    signal read_data  : std_logic_vector(31 downto 0) := (others => '0');

    function read_mux(adr : std_logic_vector;
                      power_hi : unsigned(23 downto 0);
                      power_lo : unsigned(31 downto 0);
                      peak     : unsigned(15 downto 0);
                      clips    : unsigned(23 downto 0);
                      newres   : std_logic)
        return std_logic_vector is
        variable st : std_logic_vector(31 downto 0);
    begin
        case adr is
            when "00000000000000000000000000100000" =>  -- 0x20
                return std_logic_vector(power_lo);
            when "00000000000000000000000000100100" =>  -- 0x24
                return std_logic_vector(x"00" & power_hi);
            when "00000000000000000000000000101000" =>  -- 0x28
                return x"0000" & std_logic_vector(peak);
            when "00000000000000000000000000101100" =>  -- 0x2C
                return x"00" & std_logic_vector(clips);
            when "00000000000000000000000000110000" =>  -- 0x30
                st := x"00000100";  -- minor = 1, major = 0
                st(0) := newres;
                return st;
            when "00000000000000000000000000110100" =>  -- 0x34
                return x"00000100";
            when others =>
                return x"DEADBEEF";
        end case;
    end function;


    -- =================================================================
    -- CDC salida: sys -> dominio RX.
    -- Cada palabra: 2 FF del valor, 2 FF del bit de peticion, y al ver el
    -- flanco, 3 ciclos despues se actualiza el puerto.
    -- =================================================================

    signal rx_dec_s1, rx_dec_s2  : unsigned(15 downto 0);
    signal rx_dec_r1, rx_dec_r2  : std_logic;
    signal rx_dec_cnt            : unsigned(1 downto 0);
    signal rx_shf_s1, rx_shf_s2  : unsigned(7 downto 0);
    signal rx_shf_r1, rx_shf_r2  : std_logic;
    signal rx_shf_cnt            : unsigned(1 downto 0);
    signal rx_dph_s1, rx_dph_s2  : unsigned(15 downto 0);
    signal rx_dph_r1, rx_dph_r2  : std_logic;
    signal rx_dph_cnt            : unsigned(1 downto 0);
    signal pm_win_s1, pm_win_s2  : unsigned(23 downto 0);
    signal pm_win_r1, pm_win_r2  : std_logic;
    signal pm_win_cnt            : unsigned(1 downto 0);
    signal pm_thr_s1, pm_thr_s2  : unsigned(15 downto 0);
    signal pm_thr_r1, pm_thr_r2  : std_logic;
    signal pm_thr_cnt            : unsigned(1 downto 0);


    -- =================================================================
    -- CDC salida: sys -> dominio TX.
    -- =================================================================

    signal tx_int_s1, tx_int_s2  : unsigned(15 downto 0);
    signal tx_int_r1, tx_int_r2  : std_logic;
    signal tx_int_cnt            : unsigned(1 downto 0);
    signal tx_shf_s1, tx_shf_s2  : unsigned(7 downto 0);
    signal tx_shf_r1, tx_shf_r2  : std_logic;
    signal tx_shf_cnt            : unsigned(1 downto 0);
    signal tx_dph_s1, tx_dph_s2  : unsigned(15 downto 0);
    signal tx_dph_r1, tx_dph_r2  : std_logic;
    signal tx_dph_cnt            : unsigned(1 downto 0);


    -- =================================================================
    -- CDC entrada: dominio RX (power meter) -> sys.
    -- =================================================================

    signal res_power_d : unsigned(55 downto 0) := (others => '0');
    signal res_peak_d  : unsigned(15 downto 0) := (others => '0');
    signal res_clips_d : unsigned(23 downto 0) := (others => '0');
    signal res_req_d   : std_logic := '0';

    signal res_power1, res_power2 : unsigned(55 downto 0);
    signal res_peak1,  res_peak2  : unsigned(15 downto 0);
    signal res_clips1, res_clips2 : unsigned(23 downto 0);
    signal res_req1,   res_req2   : std_logic;
    signal res_cnt     : unsigned(1 downto 0) := "11";

    -- Pulso de un ciclo: el host ha leido un registro de resultado y el flag
    -- de "hay resultado nuevo" debe bajarse. Va por senal porque el flag lo
    -- conduce sys_result y en VHDL un registro solo puede tener UN proceso
    -- que lo escriba: si lo tocaran los dos, Quartus lo rechaza con
    -- "Can't resolve multiple constant drivers".
    signal result_clear : std_logic := '0';


begin

    wb_slave : process(wb_clk, wb_rst)
    begin
        if wb_rst = '1' then
            pend_valid <= '0';
            read_data  <= (others => '0');
            -- Registros de control al estado de bypass/defecto.
            rx_dec_reg   <= to_unsigned(1, 16);
            rx_shift_reg <= (others => '0');
            rx_dph_reg   <= (others => '0');
            pm_win_reg   <= to_unsigned(1, 24);
            pm_thr_reg   <= to_unsigned(32767, 16);
            tx_int_reg   <= to_unsigned(1, 16);
            tx_shift_reg <= (others => '0');
            tx_dph_reg   <= (others => '0');
            result_clear <= '0';
            -- pm_power_*, pm_peak_out, pm_clips_out y result_new NO se tocan
            -- aqui: los conduce sys_result, que tiene su propio reset.

        elsif rising_edge(wb_clk) then
            result_clear <= '0';
            if wb_stb = '1' and wb_cyc = '1' then
                -- Transaccion presente en este ciclo: se lantea para el
                -- ACK del ciclo siguiente.
                pend_valid <= '1';
                pend_we    <= wb_we;
                pend_adr   <= wb_adr;

                if wb_we = '0' then
                    read_data <= read_mux(wb_adr, pm_power_hi, pm_power_lo,
                                           pm_peak_out, pm_clips_out,
                                           result_new);
                    -- Leer cualquier registro de resultado limpia el flag.
                    case wb_adr(7 downto 2) is
                        when "001000" | "001001" | "001010" | "001011" =>
                            result_clear <= '1';
                        when others =>
                            null;
                    end case;
                else
                    case wb_adr(7 downto 2) is
                        when "000000" =>  -- 0x00
                            rx_dec_reg  <= unsigned(wb_dat_o(15 downto 0));
                            rx_dec_req  <= not rx_dec_req;
                        when "000100" =>  -- 0x04
                            rx_shift_reg <= unsigned(wb_dat_o(7 downto 0));
                            rx_shift_req <= not rx_shift_req;
                        when "001000" =>  -- 0x08
                            rx_dph_reg  <= unsigned(wb_dat_o(15 downto 0));
                            rx_dph_req  <= not rx_dph_req;
                        when "001100" =>  -- 0x0C
                            pm_win_reg  <= unsigned(wb_dat_o(23 downto 0));
                            pm_win_req  <= not pm_win_req;
                        when "010000" =>  -- 0x10
                            pm_thr_reg  <= unsigned(wb_dat_o(15 downto 0));
                            pm_thr_req  <= not pm_thr_req;
                        when "010100" =>  -- 0x14
                            tx_int_reg  <= unsigned(wb_dat_o(15 downto 0));
                            tx_int_req  <= not tx_int_req;
                        when "011000" =>  -- 0x18
                            tx_shift_reg <= unsigned(wb_dat_o(7 downto 0));
                            tx_shift_req <= not tx_shift_req;
                        when "011100" =>  -- 0x1C
                            tx_dph_reg  <= unsigned(wb_dat_o(15 downto 0));
                            tx_dph_req  <= not tx_dph_req;
                        when others =>
                            null;
                    end case;
                end if;
            else
                pend_valid <= '0';
            end if;
        end if;
    end process;

    wb_ack   <= pend_valid;
    wb_dat_i <= read_data when (pend_valid = '1' and pend_we = '0')
                else (others => '0');

    rx_sync : process(rx_clk, rx_rst)
    begin
        if rx_rst = '1' then
            rx_dec_s1 <= (others => '0'); rx_dec_s2 <= (others => '0');
            rx_dec_r1 <= '0'; rx_dec_r2 <= '0';
            rx_dec_cnt <= "11";
            rx_shf_s1 <= (others => '0'); rx_shf_s2 <= (others => '0');
            rx_shf_r1 <= '0'; rx_shf_r2 <= '0';
            rx_shf_cnt <= "11";
            rx_dph_s1 <= (others => '0'); rx_dph_s2 <= (others => '0');
            rx_dph_r1 <= '0'; rx_dph_r2 <= '0';
            rx_dph_cnt <= "11";
            pm_win_s1 <= (others => '0'); pm_win_s2 <= (others => '0');
            pm_win_r1 <= '0'; pm_win_r2 <= '0';
            pm_win_cnt <= "11";
            pm_thr_s1 <= (others => '0'); pm_thr_s2 <= (others => '0');
            pm_thr_r1 <= '0'; pm_thr_r2 <= '0';
            pm_thr_cnt <= "11";
            rx_decimation <= to_unsigned(1, 16);
            rx_shift <= (others => '0');
            rx_dphase <= (others => '0');
            pm_window_len <= to_unsigned(1, 24);
            pm_clip_threshold <= to_unsigned(32767, 16);
        elsif rising_edge(rx_clk) then
            -- 2 FF de valor y de peticion (cruzan alineados).
            rx_dec_s1 <= rx_dec_reg;  rx_dec_s2 <= rx_dec_s1;
            rx_dec_r1 <= rx_dec_req;  rx_dec_r2 <= rx_dec_r1;
            rx_shf_s1 <= rx_shift_reg; rx_shf_s2 <= rx_shf_s1;
            rx_shf_r1 <= rx_shift_req; rx_shf_r2 <= rx_shf_r1;
            rx_dph_s1 <= rx_dph_reg;  rx_dph_s2 <= rx_dph_s1;
            rx_dph_r1 <= rx_dph_req;  rx_dph_r2 <= rx_dph_r1;
            pm_win_s1 <= pm_win_reg;  pm_win_s2 <= pm_win_s1;
            pm_win_r1 <= pm_win_req;  pm_win_r2 <= pm_win_r1;
            pm_thr_s1 <= pm_thr_reg;  pm_thr_s2 <= pm_thr_s1;
            pm_thr_r1 <= pm_thr_req;  pm_thr_r2 <= pm_thr_r1;

            if rx_dec_r1 /= rx_dec_r2 then
                rx_dec_cnt <= "11";
            elsif rx_dec_cnt /= "00" then
                rx_dec_cnt <= rx_dec_cnt - 1;
                if rx_dec_cnt = "01" then
                    rx_decimation <= rx_dec_s2;
                end if;
            end if;

            if rx_shf_r1 /= rx_shf_r2 then
                rx_shf_cnt <= "11";
            elsif rx_shf_cnt /= "00" then
                rx_shf_cnt <= rx_shf_cnt - 1;
                if rx_shf_cnt = "01" then
                    rx_shift <= rx_shf_s2;
                end if;
            end if;

            if rx_dph_r1 /= rx_dph_r2 then
                rx_dph_cnt <= "11";
            elsif rx_dph_cnt /= "00" then
                rx_dph_cnt <= rx_dph_cnt - 1;
                if rx_dph_cnt = "01" then
                    rx_dphase <= signed(rx_dph_s2);
                end if;
            end if;

            if pm_win_r1 /= pm_win_r2 then
                pm_win_cnt <= "11";
            elsif pm_win_cnt /= "00" then
                pm_win_cnt <= pm_win_cnt - 1;
                if pm_win_cnt = "01" then
                    pm_window_len <= pm_win_s2;
                end if;
            end if;

            if pm_thr_r1 /= pm_thr_r2 then
                pm_thr_cnt <= "11";
            elsif pm_thr_cnt /= "00" then
                pm_thr_cnt <= pm_thr_cnt - 1;
                if pm_thr_cnt = "01" then
                    pm_clip_threshold <= pm_thr_s2;
                end if;
            end if;
        end if;
    end process;

    tx_sync : process(tx_clk, tx_rst)
    begin
        if tx_rst = '1' then
            tx_int_s1 <= (others => '0'); tx_int_s2 <= (others => '0');
            tx_int_r1 <= '0'; tx_int_r2 <= '0';
            tx_int_cnt <= "11";
            tx_shf_s1 <= (others => '0'); tx_shf_s2 <= (others => '0');
            tx_shf_r1 <= '0'; tx_shf_r2 <= '0';
            tx_shf_cnt <= "11";
            tx_dph_s1 <= (others => '0'); tx_dph_s2 <= (others => '0');
            tx_dph_r1 <= '0'; tx_dph_r2 <= '0';
            tx_dph_cnt <= "11";
            tx_interpolation <= to_unsigned(1, 16);
            tx_shift <= (others => '0');
            tx_dphase <= (others => '0');
        elsif rising_edge(tx_clk) then
            tx_int_s1 <= tx_int_reg;  tx_int_s2 <= tx_int_s1;
            tx_int_r1 <= tx_int_req;  tx_int_r2 <= tx_int_r1;
            tx_shf_s1 <= tx_shift_reg; tx_shf_s2 <= tx_shf_s1;
            tx_shf_r1 <= tx_shift_req; tx_shf_r2 <= tx_shf_r1;
            tx_dph_s1 <= tx_dph_reg;  tx_dph_s2 <= tx_dph_s1;
            tx_dph_r1 <= tx_dph_req;  tx_dph_r2 <= tx_dph_r1;

            if tx_int_r1 /= tx_int_r2 then
                tx_int_cnt <= "11";
            elsif tx_int_cnt /= "00" then
                tx_int_cnt <= tx_int_cnt - 1;
                if tx_int_cnt = "01" then
                    tx_interpolation <= tx_int_s2;
                end if;
            end if;

            if tx_shf_r1 /= tx_shf_r2 then
                tx_shf_cnt <= "11";
            elsif tx_shf_cnt /= "00" then
                tx_shf_cnt <= tx_shf_cnt - 1;
                if tx_shf_cnt = "01" then
                    tx_shift <= tx_shf_s2;
                end if;
            end if;

            if tx_dph_r1 /= tx_dph_r2 then
                tx_dph_cnt <= "11";
            elsif tx_dph_cnt /= "00" then
                tx_dph_cnt <= tx_dph_cnt - 1;
                if tx_dph_cnt = "01" then
                    tx_dphase <= signed(tx_dph_s2);
                end if;
            end if;
        end if;
    end process;

    rx_result : process(rx_clk, rx_rst)
    begin
        if rx_rst = '1' then
            res_power_d <= (others => '0');
            res_peak_d  <= (others => '0');
            res_clips_d <= (others => '0');
            res_req_d   <= '0';
        elsif rising_edge(rx_clk) then
            if pm_result_valid = '1' then
                res_power_d <= pm_power_sum;
                res_peak_d  <= pm_peak_mag;
                res_clips_d <= pm_clip_count;
                res_req_d   <= not res_req_d;
            end if;
        end if;
    end process;

    sys_result : process(wb_clk, wb_rst)
    begin
        if wb_rst = '1' then
            res_power1 <= (others => '0'); res_power2 <= (others => '0');
            res_peak1  <= (others => '0'); res_peak2  <= (others => '0');
            res_clips1 <= (others => '0'); res_clips2 <= (others => '0');
            res_req1   <= '0'; res_req2   <= '0';
            res_cnt    <= "11";
            pm_power_hi  <= (others => '0');
            pm_power_lo  <= (others => '0');
            pm_peak_out  <= (others => '0');
            pm_clips_out <= (others => '0');
            result_new   <= '0';
        elsif rising_edge(wb_clk) then
            -- La limpieza va PRIMERO para que un resultado nuevo que llegue en
            -- el mismo ciclo la pise: perder una medida es peor que devolver
            -- la misma dos veces.
            if result_clear = '1' then
                result_new <= '0';
            end if;

            res_power1 <= res_power_d; res_power2 <= res_power1;
            res_peak1  <= res_peak_d;  res_peak2  <= res_peak1;
            res_clips1 <= res_clips_d; res_clips2 <= res_clips1;
            res_req1   <= res_req_d;   res_req2   <= res_req1;

            if res_req1 /= res_req2 then
                res_cnt <= "11";
            elsif res_cnt /= "00" then
                res_cnt <= res_cnt - 1;
                if res_cnt = "01" then
                    pm_power_hi  <= res_power2(55 downto 32);
                    pm_power_lo  <= res_power2(31 downto 0);
                    pm_peak_out  <= res_peak2;
                    pm_clips_out <= res_clips2;
                    result_new   <= '1';
                end if;
            end if;
        end if;
    end process;

end architecture;