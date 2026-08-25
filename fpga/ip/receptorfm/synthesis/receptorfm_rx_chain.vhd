-- receptorfm_rx_chain.vhd
--
-- Cadena de recepcion de receptorFM: lo que se mete entre el mux de rx.vhd y
-- el fifo_writer.
--
--   in_i/in_q/in_valid
--     -> cic_decimator (I)  \
--     -> cic_decimator (Q)  /   diezmado en fabric, R en caliente
--     -> nco_mixer              traslacion sin retunear el AD9361
--     -> power_meter (toma)     medida de potencia del canal ya mezclado
--     -> out_i/out_q/out_valid
--
-- POR QUE ESTE ORDEN
--   El CIC va primero porque el NCO y el power meter trabajan entonces a la
--   tasa baja, que es mucho mas barato en logica. El power meter va DESPUES
--   del NCO porque la metrica que quiere el barrido es la potencia del canal
--   una vez trasladado, no la de toda la banda.
--
-- POR QUE ES UN ENVOLTORIO Y NO CODIGO SUELTO EN rx.vhd
--   rx.vhd es de Nuand. Cuanto menos se toque, mas facil es rebasar un
--   cambio suyo y mas facil es leer el diff. Aqui dentro no se usa ningun
--   tipo de bladerf_p, asi que este fichero se compila y se simula solo.
--
-- BYPASS
--   Con decimation=1, out_shift=0 y dphase=0 la cadena es transparente bit a
--   bit (con un retardo fijo): el CIC con R=1 cancela integradores contra
--   peines y el NCO con dphase=0 multiplica por (1,0). Ese es el modo que
--   debe comportarse EXACTAMENTE como el firmware de Nuand, y es el A/B
--   contra lo conocido si algo va raro.

library ieee;
    use ieee.std_logic_1164.all;
    use ieee.numeric_std.all;

entity receptorfm_rx_chain is
    generic (
        SAMPLE_WIDTH : positive := 16;
        N_STAGES     : positive := 4;
        M_DELAY      : positive := 1;
        R_MAX        : positive := 64;
        ACCUM_WIDTH  : positive := 56
    );
    port (
        clock          : in  std_logic;
        reset          : in  std_logic;

        -- Control (ya sincronizado a este dominio por receptorfm_ctrl)
        decimation     : in  unsigned(15 downto 0);
        out_shift      : in  unsigned(7 downto 0);
        dphase         : in  signed(15 downto 0);
        pm_window_len  : in  unsigned(23 downto 0);
        pm_clip_thresh : in  unsigned(SAMPLE_WIDTH-1 downto 0);

        in_i           : in  signed(SAMPLE_WIDTH-1 downto 0);
        in_q           : in  signed(SAMPLE_WIDTH-1 downto 0);
        in_valid       : in  std_logic;

        out_i          : out signed(SAMPLE_WIDTH-1 downto 0);
        out_q          : out signed(SAMPLE_WIDTH-1 downto 0);
        out_valid      : out std_logic;

        -- Resultados del power meter (los recoge receptorfm_ctrl)
        pm_power_sum   : out unsigned(ACCUM_WIDTH-1 downto 0);
        pm_peak_mag    : out unsigned(SAMPLE_WIDTH-1 downto 0);
        pm_clip_count  : out unsigned(23 downto 0);
        pm_result_valid: out std_logic
    );
end entity;

architecture arch of receptorfm_rx_chain is

    signal dec_i       : signed(SAMPLE_WIDTH-1 downto 0);
    signal dec_q       : signed(SAMPLE_WIDTH-1 downto 0);
    signal dec_valid_i : std_logic;
    signal dec_valid_q : std_logic;

    signal mix_i       : signed(SAMPLE_WIDTH-1 downto 0);
    signal mix_q       : signed(SAMPLE_WIDTH-1 downto 0);
    signal mix_valid   : std_logic;

begin

    -- Las dos ramas del CIC reciben exactamente el mismo control y el mismo
    -- in_valid, asi que avanzan en lockstep y sus out_valid coinciden ciclo a
    -- ciclo. Se usa el de la rama I; el de la Q queda como comprobacion
    -- durante la simulacion (ver la assert de abajo).
    U_cic_i : entity work.cic_decimator
        generic map (
            N_STAGES     => N_STAGES,
            M_DELAY      => M_DELAY,
            R_MAX        => R_MAX,
            INPUT_WIDTH  => SAMPLE_WIDTH,
            OUTPUT_WIDTH => SAMPLE_WIDTH
        )
        port map (
            clock      => clock,
            reset      => reset,
            decimation => decimation,
            out_shift  => out_shift,
            in_sample  => in_i,
            in_valid   => in_valid,
            out_sample => dec_i,
            out_valid  => dec_valid_i
        );

    U_cic_q : entity work.cic_decimator
        generic map (
            N_STAGES     => N_STAGES,
            M_DELAY      => M_DELAY,
            R_MAX        => R_MAX,
            INPUT_WIDTH  => SAMPLE_WIDTH,
            OUTPUT_WIDTH => SAMPLE_WIDTH
        )
        port map (
            clock      => clock,
            reset      => reset,
            decimation => decimation,
            out_shift  => out_shift,
            in_sample  => in_q,
            in_valid   => in_valid,
            out_sample => dec_q,
            out_valid  => dec_valid_q
        );

    -- synthesis translate_off
    -- Si esto salta, las dos ramas se han desincronizado y la salida seria
    -- una mezcla de muestras de instantes distintos: I de una, Q de otra.
    check_lockstep : process(clock)
    begin
        if( rising_edge(clock) and reset = '0' ) then
            assert dec_valid_i = dec_valid_q
                report "receptorfm_rx_chain: las ramas I y Q del CIC se han desincronizado"
                severity failure;
        end if;
    end process;
    -- synthesis translate_on

    U_mixer : entity work.nco_mixer
        generic map (
            SAMPLE_WIDTH => SAMPLE_WIDTH
        )
        port map (
            clock     => clock,
            reset     => reset,
            dphase    => dphase,
            in_i      => dec_i,
            in_q      => dec_q,
            in_valid  => dec_valid_i,
            out_i     => mix_i,
            out_q     => mix_q,
            out_valid => mix_valid
        );

    -- El power meter es una TOMA: observa la salida pero no la retiene ni la
    -- retrasa. Si se colgara en serie, un fallo suyo cortaria las muestras.
    U_power : entity work.power_meter
        generic map (
            SAMPLE_WIDTH => SAMPLE_WIDTH,
            ACCUM_WIDTH  => ACCUM_WIDTH
        )
        port map (
            clock          => clock,
            reset          => reset,
            window_len     => pm_window_len,
            clip_threshold => pm_clip_thresh,
            in_i           => mix_i,
            in_q           => mix_q,
            in_valid       => mix_valid,
            power_sum      => pm_power_sum,
            peak_mag       => pm_peak_mag,
            clip_count     => pm_clip_count,
            result_valid   => pm_result_valid
        );

    out_i     <= mix_i;
    out_q     <= mix_q;
    out_valid <= mix_valid;

end architecture;
