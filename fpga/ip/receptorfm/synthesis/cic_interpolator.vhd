-- cic_interpolator.vhd
--
-- Interpolador CIC para la cadena TX. Es el espejo del cic_decimator.
--
-- POR QUÉ
-- -------
-- Igual que en RX, la cadena TX del diseño `hosted` es un tubo recto: lo que
-- manda el PC va tal cual al AD9361. Para emitir una señal de banda estrecha
-- (una portadora modulada en FM, una ráfaga, un tono) hay que generarla en el
-- PC al ritmo COMPLETO del conversor y empujarla entera por USB. Se gasta
-- ancho de banda de USB en transportar información que no está ahí: una señal
-- de 200 kHz enviada a 2 Msps es 90 % relleno.
--
-- Con el interpolador dentro:
--   * El PC genera al ritmo justo de la señal y el FPGA la sube.
--   * El USB deja de limitar cuántas señales simultáneas se pueden emitir.
--   * Combinado con nco_mixer, se pueden colocar varias portadoras en
--     posiciones distintas de la banda sin tocar el sintetizador.
--
-- ESTRUCTURA (inversa a la del diezmador)
-- ---------------------------------------
--   entrada ──> N peines ──> ↑R (rellenar con ceros) ──> N integradores ──> salida
--               (ritmo bajo)                             (ritmo alto)
--
-- Los peines van ANTES, al ritmo bajo, que es donde son baratos. El relleno
-- con ceros es lo que crea las réplicas espectrales, y los integradores son
-- los que las filtran.
--
-- CONTROL DE FLUJO
-- ----------------
-- Por cada muestra de entrada salen R de salida, así que el bloque no puede
-- aceptar otra entrada hasta haberlas emitido todas. Eso lo indica
-- `in_ready`: ignorarlo y meter muestras a destiempo produce una señal que
-- "casi" está bien y cuyo error es dificilísimo de ver en un espectro.
--
-- RITMO (verificado con el modelo dorado, fpga/sim/check_cic_interp.py):
-- el bloque tarda **R ciclos por muestra de entrada**. En el último ciclo de
-- salida del grupo, `in_ready` vuelve a ponerse a 1 y, si hay entrada
-- nueva, se peina en ese mismo ciclo (solape): la salida del grupo actual y
-- el proceso del siguiente comparten el ciclo. Con R=1 el bloque es bypass
-- transparente (1 ciclo por muestra, salida = entrada con retardo fijo).
-- Una implementación ingenua que no hace el solape tarda R+1 ciclos por
-- muestra: la señal sale a fs/(R+1) en vez de fs/R, y con R=1 ni siquiera
-- es bypass.

library ieee;
    use ieee.std_logic_1164.all;
    use ieee.numeric_std.all;

library work;
    use work.receptorfm_dsp_p.all;

entity cic_interpolator is
    generic (
        N_STAGES     : positive := 4;
        M_DELAY      : positive := 1;
        R_MAX        : positive := 64;
        INPUT_WIDTH  : positive := 16;
        OUTPUT_WIDTH : positive := 16
    );
    port (
        clock         : in  std_logic;
        reset         : in  std_logic;

        --! Factor de interpolación activo (1..R_MAX).
        interpolation : in  unsigned(15 downto 0);

        --! Desplazamiento de salida para deshacer la ganancia del filtro,
        --! que en un interpolador es (R*M)^N / R. Lo fija el software.
        out_shift     : in  unsigned(7 downto 0);

        in_sample     : in  signed(INPUT_WIDTH-1 downto 0);
        in_valid      : in  std_logic;
        --! '1' cuando el bloque puede aceptar una muestra nueva: en reposo
        --! y en el último ciclo de salida del grupo actual (solape).
        in_ready      : out std_logic;

        out_sample    : out signed(OUTPUT_WIDTH-1 downto 0);
        out_valid     : out std_logic
    );
end entity;

architecture arch of cic_interpolator is

    constant GROWTH : positive := cic_growth_bits(N_STAGES, M_DELAY, R_MAX);
    constant ACC_W  : positive := INPUT_WIDTH + GROWTH;

    type acc_array_t is array (natural range <>) of signed(ACC_W-1 downto 0);

    signal comb_delay : acc_array_t(0 to N_STAGES-1) := (others => (others => '0'));
    signal integrator : acc_array_t(0 to N_STAGES-1) := (others => (others => '0'));

    signal stuff_count : unsigned(15 downto 0) := (others => '0');
    signal interp_act  : unsigned(15 downto 0) := to_unsigned(1, 16);

    --! `interp_act - 1` ya calculado. El analizador de tiempos encontro el
    --! camino critico aqui: el restador de 16 bits estaba DELANTE de la
    --! comparacion que gobierna la cadena de peines, y la cadena entera
    --! colgaba de el. Precalcularlo lo saca del camino sin cambiar nada de
    --! la semantica: se escribe en los mismos ciclos que interp_act.
    signal interp_last : unsigned(15 downto 0) := (others => '0');
    signal busy        : std_logic := '0';

    --! Valor que entra a los integradores en este ciclo: la salida del peine
    --! en el primer ciclo del grupo, cero en el resto (relleno).
    signal stuff_value : signed(ACC_W-1 downto 0) := (others => '0');

    --! Salida ya desplazada, antes de saturar. El camino
    --! integrador -> desplazamiento variable -> saturacion no cabia en un
    --! ciclo de 8 ns. Solo cambia el retardo, no la secuencia ni el caudal.
    signal shifted_out : signed(ACC_W-1 downto 0) := (others => '0');
    signal shifted_v   : std_logic := '0';

begin

    -- En reposo, y además en el último ciclo de salida del grupo actual:
    -- ahí se aprovecha para peinar la entrada siguiente (solape).
    in_ready <= '1' when (busy = '0')
                             or (busy = '1' and stuff_count >= interp_last)
                    else '0';

    process(clock, reset)
        variable v_comb : signed(ACC_W-1 downto 0);
        variable v_out  : signed(ACC_W-1 downto 0);
        variable v_int  : signed(ACC_W-1 downto 0);
        variable feed   : signed(ACC_W-1 downto 0);
    begin
        if reset = '1' then
            comb_delay  <= (others => (others => '0'));
            integrator  <= (others => (others => '0'));
            stuff_count <= (others => '0');
            interp_act  <= to_unsigned(1, 16);
            interp_last <= (others => '0');
            busy        <= '0';
            stuff_value <= (others => '0');
            shifted_out <= (others => '0');
            shifted_v   <= '0';
            out_sample  <= (others => '0');
            out_valid   <= '0';

        elsif rising_edge(clock) then
            shifted_v <= '0';
            out_valid <= '0';

            -- Etapa de salida: saturar lo que se desplazo el ciclo anterior.
            if shifted_v = '1' then
                out_sample <= saturate(shifted_out, OUTPUT_WIDTH);
                out_valid  <= '1';
            end if;

            if busy = '0' then
                if in_valid = '1' then
                    -- Cadena de peines, a ritmo de entrada.
                    v_comb := resize(in_sample, ACC_W);
                    for k in 0 to N_STAGES-1 loop
                        v_out         := v_comb - comb_delay(k);
                        comb_delay(k) <= v_comb;
                        v_comb        := v_out;
                    end loop;

                    stuff_value <= v_comb;
                    stuff_count <= (others => '0');
                    busy        <= '1';

                    if interpolation >= 1 and interpolation <= to_unsigned(R_MAX, 16) then
                        interp_act  <= interpolation;
                        interp_last <= interpolation - 1;
                    end if;
                end if;

            else
                -- Relleno con ceros + integradores, a ritmo de salida.
                if stuff_count = 0 then
                    feed := stuff_value;
                else
                    feed := (others => '0');
                end if;

                v_int := feed + integrator(0);
                integrator(0) <= v_int;
                for k in 1 to N_STAGES-1 loop
                    v_int := integrator(k-1) + integrator(k);
                    integrator(k) <= v_int;
                end loop;

                shifted_out <= shift_right(integrator(N_STAGES-1),
                                           to_integer(out_shift));
                shifted_v   <= '1';

                if stuff_count >= interp_last then
                    -- Último ciclo de salida del grupo: se reinicia el
                    -- contador y, si hay entrada nueva, se peina YA (solape).
                    -- El nuevo stuff_value entra al primer integrador el
                    -- ciclo siguiente (feed cuando stuff_count = 0).
                    stuff_count <= (others => '0');

                    if in_valid = '1' then
                        v_comb := resize(in_sample, ACC_W);
                        for k in 0 to N_STAGES-1 loop
                            v_out         := v_comb - comb_delay(k);
                            comb_delay(k) <= v_comb;
                            v_comb        := v_out;
                        end loop;

                        stuff_value <= v_comb;
                        busy        <= '1';

                        if interpolation >= 1 and interpolation <=
                                               to_unsigned(R_MAX, 16) then
                            interp_act  <= interpolation;
                            interp_last <= interpolation - 1;
                        end if;
                    else
                        busy <= '0';
                    end if;
                else
                    stuff_count <= stuff_count + 1;
                end if;
            end if;
        end if;
    end process;

end architecture;
