-- cic_decimator.vhd
--
-- Diezmador CIC (Cascaded Integrator-Comb) para la cadena RX.
--
-- POR QUÉ
-- -------
-- La cadena RX del diseño `hosted` es un tubo recto: lo que sale del AD9361
-- va tal cual al FX3 y de ahí al USB. Eso obliga a elegir entre ancho de
-- banda y caudal: para escuchar un canal de FM de 200 kHz hay que traerse
-- 2 Msps por USB y tirar el 90 % en el PC.
--
-- Con el CIC dentro del FPGA se muestrea ancho y se entrega estrecho:
--   * El USB deja de ser el cuello de botella de los barridos.
--   * Se gana SNR por procesado: diezmar por R con un filtro adecuado
--     mejora ~10*log10(R) dB. Diezmar por 32 son ~15 dB gratis.
--
-- POR QUÉ CIC Y NO FIR
-- --------------------
-- El CIC no tiene multiplicadores: solo sumas y restas. Eso permite factores
-- de diezmado grandes y variables en tiempo de ejecución sin recalcular
-- coeficientes ni gastar bloques DSP. A cambio su respuesta no es plana
-- (caída "droop" hacia el borde de banda), que se corrige después con un FIR
-- pequeño trabajando ya al ritmo bajo — que es justo donde sale barato.
--
-- ESTRUCTURA
-- ----------
--   entradas ──> N integradores ──> ↓R ──> N peines ──> salida
--                (ritmo alto)              (ritmo bajo)
--
-- El truco del CIC es que los peines van DESPUÉS del diezmado, así que solo
-- N restas por muestra de salida en vez de por muestra de entrada.

library ieee;
    use ieee.std_logic_1164.all;
    use ieee.numeric_std.all;

library work;
    use work.receptorfm_dsp_p.all;

entity cic_decimator is
    generic (
        --! Etapas del CIC. 4 es el compromiso habitual: suficiente rechazo
        --! de las bandas que se pliegan sin un droop inmanejable.
        N_STAGES    : positive := 4;

        --! Retardo diferencial de los peines. 1 salvo casos raros.
        M_DELAY     : positive := 1;

        --! Diezmado máximo soportado. Dimensiona los acumuladores, así que
        --! subirlo cuesta lógica aunque no se use.
        R_MAX       : positive := 64;

        INPUT_WIDTH  : positive := 16;
        OUTPUT_WIDTH : positive := 16
    );
    port (
        clock       : in  std_logic;
        reset       : in  std_logic;

        --! Factor de diezmado activo (1..R_MAX). Se puede cambiar en caliente;
        --! el cambio se aplica de forma limpia al terminar el grupo en curso.
        decimation  : in  unsigned(15 downto 0);

        --! Desplazamiento a la derecha aplicado a la salida para deshacer la
        --! ganancia (R*M)^N. Lo fija el software porque depende de R:
        --! shift = ceil(N*log2(R*M)). Dejarlo como puerto evita tener que
        --! resintetizar cada vez que se cambia el diezmado.
        out_shift   : in  unsigned(7 downto 0);

        in_sample   : in  signed(INPUT_WIDTH-1 downto 0);
        in_valid    : in  std_logic;

        out_sample  : out signed(OUTPUT_WIDTH-1 downto 0);
        out_valid   : out std_logic
    );
end entity;

architecture arch of cic_decimator is

    constant GROWTH : positive := cic_growth_bits(N_STAGES, M_DELAY, R_MAX);
    constant ACC_W  : positive := INPUT_WIDTH + GROWTH;

    type acc_array_t is array (natural range <>) of signed(ACC_W-1 downto 0);

    signal integrator : acc_array_t(0 to N_STAGES-1) := (others => (others => '0'));
    signal comb_delay : acc_array_t(0 to N_STAGES-1) := (others => (others => '0'));

    signal sample_count : unsigned(15 downto 0) := (others => '0');
    signal decim_active : unsigned(15 downto 0) := to_unsigned(1, 16);

    --! Mitad de los peines que se hacen en la primera etapa del cauce.
    constant HALF : positive := (N_STAGES + 1) / 2;

    -- CAUCE DE SALIDA
    -- --------------
    -- La version anterior hacia en UN SOLO ciclo: los N peines encadenados
    -- (restas de ACC_W bits, una detras de otra), el desplazamiento variable
    -- (un barrel shifter de ACC_W bits gobernado por out_shift) y la
    -- saturacion. Medido por el analizador de tiempos: 14,885 ns de camino
    -- combinacional contra un reloj RX de 8 ns. El diseno NO cerraba timing.
    --
    -- Ahora va en tres etapas. Cada muestra de la tasa baja sigue pasando por
    -- todos los peines y en el mismo orden, asi que la SECUENCIA de salida es
    -- identica: lo unico que cambia es que aparece tres ciclos mas tarde.
    -- El caudal no cambia (una muestra por ciclo si R=1).
    signal c1_data  : signed(ACC_W-1 downto 0) := (others => '0');
    signal c1_valid : std_logic := '0';
    signal c2_data  : signed(ACC_W-1 downto 0) := (others => '0');
    signal c2_valid : std_logic := '0';

    -- El desplazamiento variable (barrel shifter de ACC_W bits gobernado por
    -- out_shift) y la saturacion tampoco caben juntos en un ciclo de 8 ns.
    -- Se parten: primero desplazar, luego saturar.
    signal c3_data  : signed(ACC_W-1 downto 0) := (others => '0');
    signal c3_valid : std_logic := '0';

begin

    process(clock, reset)
        variable v_int  : signed(ACC_W-1 downto 0);
        variable v_comb : signed(ACC_W-1 downto 0);
        variable v_out  : signed(ACC_W-1 downto 0);
    begin
        if reset = '1' then
            integrator   <= (others => (others => '0'));
            comb_delay   <= (others => (others => '0'));
            sample_count <= (others => '0');
            decim_active <= to_unsigned(1, 16);
            c1_data      <= (others => '0');
            c1_valid     <= '0';
            c2_data      <= (others => '0');
            c2_valid     <= '0';
            c3_data      <= (others => '0');
            c3_valid     <= '0';
            out_sample   <= (others => '0');
            out_valid    <= '0';

        elsif rising_edge(clock) then
            c1_valid  <= '0';
            c2_valid  <= '0';
            c3_valid  <= '0';
            out_valid <= '0';

            -- --- Etapa 0: integradores y diezmado, a ritmo de entrada ---
            if in_valid = '1' then

                -- Se deja desbordar a proposito: la aritmetica modular de
                -- complemento a dos hace que integrador y peine se cancelen
                -- exactamente, siempre que el acumulador tenga los bits de
                -- crecimiento. Es la propiedad que hace funcionar al CIC.
                v_int := resize(in_sample, ACC_W) + integrator(0);
                integrator(0) <= v_int;
                for k in 1 to N_STAGES-1 loop
                    v_int := integrator(k-1) + integrator(k);
                    integrator(k) <= v_int;
                end loop;

                if sample_count >= decim_active - 1 then
                    sample_count <= (others => '0');

                    -- Se recoge aqui el cambio de R pedido por software: solo
                    -- en el limite de grupo, para no producir un salto de fase
                    -- a mitad de una ventana.
                    if decimation >= 1 and decimation <= to_unsigned(R_MAX, 16) then
                        decim_active <= decimation;
                    end if;

                    -- --- Etapa 1: primera mitad de los peines ---
                    v_comb := integrator(N_STAGES-1);
                    for k in 0 to HALF-1 loop
                        v_out         := v_comb - comb_delay(k);
                        comb_delay(k) <= v_comb;
                        v_comb        := v_out;
                    end loop;
                    c1_data  <= v_comb;
                    c1_valid <= '1';
                else
                    sample_count <= sample_count + 1;
                end if;
            end if;

            -- --- Etapa 2: segunda mitad de los peines ---
            -- Va fuera del `if in_valid` a proposito: es una etapa de cauce,
            -- la gobierna su propio valid. Cada peine sigue viendo muestras
            -- consecutivas de la tasa baja y en orden, que es lo unico que
            -- necesita para dar el mismo resultado.
            if c1_valid = '1' then
                v_comb := c1_data;
                for k in HALF to N_STAGES-1 loop
                    v_out         := v_comb - comb_delay(k);
                    comb_delay(k) <= v_comb;
                    v_comb        := v_out;
                end loop;
                c2_data  <= v_comb;
                c2_valid <= '1';
            end if;

            -- --- Etapa 3: deshacer la ganancia del filtro ---
            if c2_valid = '1' then
                c3_data  <= shift_right(c2_data, to_integer(out_shift));
                c3_valid <= '1';
            end if;

            -- --- Etapa 4: saturar ---
            -- Saturar, NO truncar: ver la nota en receptorfm_dsp_p.saturate.
            if c3_valid = '1' then
                out_sample <= saturate(c3_data, OUTPUT_WIDTH);
                out_valid  <= '1';
            end if;
        end if;
    end process;

end architecture;
